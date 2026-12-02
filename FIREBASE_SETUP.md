# Firebase Live Database setup

1. https://console.firebase.google.com → Create project
2. Build → Realtime Database → Create (start in test mode, then lock rules)
3. Project settings → Service accounts → Generate new private key → JSON download
4. Rename JSON to `firebase-service-account.json` OR put contents in env

## Local
```bash
export FIREBASE_DATABASE_URL="https://YOUR_PROJECT-default-rtdb.firebaseio.com"
export FIREBASE_CREDENTIALS_PATH="./firebase-service-account.json"
# or:
# export FIREBASE_CREDENTIALS_JSON='{"type":"service_account",...}'
uvicorn main:app --host 0.0.0.0 --port 8000
```

## Render
Environment:
- FIREBASE_DATABASE_URL = https://YOUR_PROJECT-default-rtdb.firebaseio.com
- FIREBASE_CREDENTIALS_JSON = full JSON of service account (one line)

Realtime Database rules (production):
```json
{
  "rules": {
    ".read": false,
    ".write": false
  }
}
```
(Admin SDK ignores these rules — only your server writes.)

Users / keys / sections persist on Firebase.
Large data files still go under ./databases/ on the server disk.
