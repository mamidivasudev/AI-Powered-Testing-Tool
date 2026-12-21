# RecordOnceAI V0.1 • User Manual patch

This patch is for the existing project. Keep your app.py, existing dependencies, storage and settings.

## Install on Windows

1. Close RecordOnceAI. Back up core/agent/menu_crawler.py, core/browser/engine.py and ui/main_window.py. If you edited them since sharing the project, merge those changes first.
2. Extract the ZIP into the existing RecordOnceAI directory containing app.py. Merge folders and replace the three files. Do not delete any existing directories.
3. Open PowerShell in that folder. In the project environment run

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements-manual.txt
   .\.venv\Scripts\python.exe app.py
   ```

   If you normally start the app differently, use your usual launcher and interpreter. The patch assumes the existing project requirements are installed. Use an installed Chrome or Edge, or install the bundled browser using python -m playwright install chromium.

## Create a manual

- Select User Manual below Settings. Enter the manual title and the test login URL. Use the app's Safety settings to allow the authorized test host and port if required.
- Use a read-only test account with synthetic data. Enter both login fields, or leave both blank for a public page. Use HTTPS for remote credentials.
- Choose the browser and the maximum sections including sign-in. Turn off numbered images for text only. Ollama is optional and off by default. Enabling it sends section descriptions and visible labels to the configured server for a short draft summary. Verify the endpoint first.
- Select Scan menus. Stop requests cancellation after the current browser or model operation. Wait for completion before closing. Check coverage warnings in the activity area.
- Select each section, review its screenshot, edit the title and text, and remove unwanted sections or images. The numbered list describes visible controls, not a sequence of actions. Required flags reflect explicit HTML attributes only.
- Use Add recording JSON to append a workflow from an existing exported RecordOnce recording. This imports enabled steps without replaying them, ignores cleanup steps and omits entered values. Verify labels, replace generic targets and add verified outcomes yourself.
- Choose Word, PDF or Both and select Export manual. Each export creates a new Manual_... folder. Drafts stay in memory and are lost on a new scan or exit.

## Coverage and privacy

This is a draft generator. A scan can miss menus, repeated labels, dynamic states, new tabs, frames or content inside scrolling panels. It does not solve OTP, CAPTCHA, SSO or multi-step logins. Script-driven (SPA) login forms work: other hosts the safety policy allows (such as reCAPTCHA) and one write to the site itself, the login, are accepted while the page starts and signs in; after that only reads from the site itself are allowed, so screens that need a POST to load their data can appear empty. A login form that explicitly says method="get" is refused. Unknown sites are allowed only after the "Allow this site?" question. The crawler disables deep form tests and uses existing safety rules. GET requests, redirects and scripted clicks can still change state. Never rely on the crawler for write protection.

The image mask covers common inputs, tables, media and elements marked data-sensitive or data-private. Plain text, custom widgets and names in labels may remain visible. Only use dummy data and check all exported content. Manual mode suppresses the ordinary crawler screenshots, JSON report and trace. Regular testing mode keeps separate menu screenshots per step. Delete old test evidence according to your retention policy.

## Optional validation

With pytest and Playwright Chromium installed, run

```powershell
python -m pytest -q tests/unit/test_user_manual.py tests/integration/test_manual_demo.py tests/unit/test_menu_crawler.py
```

The integration test runs against the included local HMS demo. For rollback restore the three original files and remove the new files listed in this ZIP.
