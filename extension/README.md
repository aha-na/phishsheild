# PhishSheild Chrome Extension (click-to-scan)

This is a Manifest V3 extension. It does not scan pages automatically. The user opens the extension popup and clicks **Scan this website** to submit the active tab URL to the PhishSheild FastAPI service.

## Local setup
1. Start the backend from the project root:
   ```powershell
   python -m uvicorn backend.main:app --reload --host 127.0.0.1 --port 8000
   ```
2. Open Chrome and visit `chrome://extensions`.
3. Turn on **Developer mode**.
4. Select **Load unpacked** and choose this `extension` folder.
5. Open an ordinary `https://` website, click the PhishSheild extension icon, then click **Scan this website**.
6. Confirm the result is also visible in the PhishSheild app's scan history.

## API configuration
The popup currently uses `http://127.0.0.1:8000`. For a deployed backend, update `API_BASE` in `popup.js` and the matching backend origin permissions/CORS configuration. Use HTTPS for a public deployment.

The extension needs the backend to be running. It cannot scan Chrome internal pages such as `chrome://extensions`.
