'use strict';
const form=document.querySelector('#login-form'), password=document.querySelector('#password'), status=document.querySelector('#login-status'), button=document.querySelector('#sign-in');
let cooldown=null;
function wait(seconds){
 const until=Date.now()+seconds*1000;button.disabled=true;
 function tick(){const left=Math.max(0,Math.ceil((until-Date.now())/1000));status.textContent=left?'Too many attempts. Try again in '+left+' seconds.':'You can try signing in again.';if(!left){clearInterval(cooldown);cooldown=null;button.disabled=false;}}
 cooldown=setInterval(tick,250);tick();
}
document.querySelector('#show-password').addEventListener('change',e=>{password.type=e.target.checked?'text':'password';});
form.addEventListener('submit',async e=>{
 e.preventDefault();if(button.disabled)return;button.disabled=true;status.textContent='Signing in…';
 try{
  const res=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json','X-Organizer':'1'},body:JSON.stringify({username:document.querySelector('#username').value,password:password.value})});
  const data=await res.json();if(res.status===429){wait(Math.max(1,Math.min(300,Number(res.headers.get('Retry-After'))||60)));return;}if(!res.ok)throw Error(data.error||'Sign in failed');
  password.value='';location.replace('/');
 }catch(e){status.textContent=e.message;password.focus();}finally{if(cooldown===null)button.disabled=false;}
});
