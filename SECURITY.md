# Security and privacy

This application is intended for **local, private use**. Keep its HTTP server
bound to loopback (`127.0.0.1`) and **do not expose the admin interface** on a
public network without additional security review and protection.

Do not commit a real photo library, database, face embeddings, model files,
private screenshots, source image collections, access tokens, cookies, or logs.
SQLite files and model binaries are excluded in `.gitignore` as a safeguard.

Report vulnerabilities privately to the repository owner rather than publishing
secrets, data, or working exploits in public issues.
