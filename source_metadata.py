"""Read publication metadata from supplied HTML or public HTTPS URLs; no image uploads."""
import http.client, socket, ssl, ipaddress, json, re
from urllib.parse import urlsplit
from html.parser import HTMLParser
from PIL import Image
LIMIT=512*1024

def clean(v,n=1000):
    return ' '.join(str(v).split())[:n]

class Parser(HTMLParser):
    def __init__(self):
        super().__init__(); self.data={}; self.images=[]; self.title=False; self.parts=[]; self.caption=False; self.captions=[]; self.ld=False; self.blocks=[]; self.buf=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='title': self.title=True
        if tag=='figcaption': self.caption=True
        if tag=='meta':
            k=(a.get('property') or a.get('name') or '').lower(); v=a.get('content') or ''
            if k in ('description','keywords','author','og:title','og:description','og:image','og:image:alt','article:tag','twitter:title','twitter:description','twitter:image:alt') and v:
                self.data.setdefault(k,[])
                if len(self.data[k])<20: self.data[k].append(clean(v))
        if tag=='img' and len(self.images)<30:
            self.images.append({k:clean(a[k]) for k in ('src','alt','title') if a.get(k)})
        if tag=='script' and a.get('type')=='application/ld+json': self.ld=True; self.buf=[]
    def handle_endtag(self,tag):
        if tag=='title': self.title=False
        if tag=='figcaption': self.caption=False
        if tag=='script' and self.ld:
            self.ld=False
            if len(self.blocks)<10:
                try: self.blocks.append(json.loads(''.join(self.buf)))
                except (ValueError,RecursionError): pass
    def handle_data(self,s):
        if self.title: self.parts.append(s)
        if self.caption and len(self.captions)<30: self.captions.append(clean(s))
        if self.ld: self.buf.append(s)

def parse_html(html):
    if not isinstance(html,str) or len(html.encode('utf-8'))>LIMIT: raise ValueError('HTML exceeds 512 KiB limit')
    p=Parser(); p.feed(html); p.close(); structured=[]
    def walk(x,depth=0):
        if depth>12 or len(structured)>=40: return
        if isinstance(x,list):
            for v in x[:100]: walk(v,depth+1)
        elif isinstance(x,dict):
            for k,v in x.items():
                if k in ('actor','author','creator','creditText','caption','keywords','headline','name'):
                    vals=v if isinstance(v,list) else [v]
                    for item in vals[:20]:
                        if isinstance(item,dict): item=item.get('name')
                        if isinstance(item,str) and len(structured)<40: structured.append({'field':k,'value':clean(item)})
                elif isinstance(v,(dict,list)): walk(v,depth+1)
    for b in p.blocks: walk(b)
    return {'title':clean(' '.join(p.parts) or next(iter(p.data.get('og:title',[])),''),240),'meta':p.data,'images':p.images,'captions':p.captions,'structured':structured}

class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Connect to the exact validated address, retaining hostname for TLS verification.
        self.sock=socket.create_connection((self.address,443),self.timeout)
        try: self.sock=self._context.wrap_socket(self.sock,server_hostname=self.host)
        except BaseException: self.sock.close(); raise

def fetch(url):
    if not isinstance(url,str) or len(url)>2048 or any(ord(c)<33 or c=='\\' for c in url): raise ValueError('Invalid source URL')
    u=urlsplit(url)
    if u.scheme!='https' or not u.hostname or u.username is not None or u.password is not None or u.port not in (None,443): raise ValueError('Use a public HTTPS URL without credentials')
    addresses=socket.getaddrinfo(u.hostname,443,type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global or ipaddress.ip_address(a[4][0]).is_multicast for a in addresses): raise ValueError('Private or non-public address blocked')
    c=PublicHTTPS(u.hostname,timeout=8,context=ssl.create_default_context()); c.address=addresses[0][4][0]
    try:
        c.request('GET',(u.path or '/')+('?' + u.query if u.query else ''),headers={'User-Agent':'PeopleOrganizer/1.10.7 metadata reader','Accept':'text/html,application/xhtml+xml','Accept-Encoding':'identity'})
        r=c.getresponse()
        if r.status!=200: raise ValueError('Source returned HTTP '+str(r.status)+'; redirects are not followed')
        if r.headers.get_content_type() not in ('text/html','application/xhtml+xml'): raise ValueError('Source is not HTML')
        if r.headers.get('Content-Encoding','identity').lower()!='identity': raise ValueError('Compressed response not supported')
        b=r.read(LIMIT+1)
        if len(b)>LIMIT: raise ValueError('Source exceeds 512 KiB limit')
        return parse_html(b.decode(r.headers.get_content_charset() or 'utf-8',errors='replace'))
    finally: c.close()

def embedded(path):
    with Image.open(path) as im:
        ex=im.getexif(); result={}
        for k,label in ((270,'description'),(315,'artist'),(33432,'copyright'),(40091,'title'),(40092,'comment'),(40093,'author'),(40094,'keywords'),(40095,'subject')):
            v=ex.get(k)
            if isinstance(v,bytes): v=v[:4096].decode('utf-16le',errors='replace').strip('\0')
            if isinstance(v,str): result[label]=clean(v)
        for k in ('Description','Title','Author','Keywords','Comment','Copyright'):
            if isinstance(im.info.get(k),str): result[k]=clean(im.info[k])
        return result
