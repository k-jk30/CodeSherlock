# Code Sherlock

Code Sherlock is a Python on-call assistant prototype. This initial backend
provides a traceback parser and a health endpoint; repository analysis,
Git-history lookup, LLM diagnosis, and test execution are planned stubs.

## Backend setup

From the Hackathon folder, create and populate the parent virtual environment:

```powershell
py -3 -m venv .\venv
.\venv\Scripts\python.exe -m pip install -r .\codesherlock\backend\requirements.txt
.\venv\Scripts\python.exe -m pip freeze | Out-File -Encoding ascii .\codesherlock\backend\requirements.txt
```

Run the tests and API from `codesherlock\backend`:

```powershell
..\..\venv\Scripts\python.exe -m pytest
..\..\venv\Scripts\Activate.ps1
uvicorn app.main:app --reload
```

If Windows group policy blocks the `uvicorn.exe` launcher, use the equivalent
module command instead:

```powershell
..\..\venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The health endpoint is `GET http://127.0.0.1:8000/health`.
