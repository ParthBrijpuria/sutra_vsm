# sandbox/

`manager.py` is the only file that knows how agent processes are hosted.

- **Stage 0a (now):** `LocalSandbox` + `LocalExecutor`. Each run gets a fresh temp folder, `%TEMP%\vsm-runs\<run_id>\work`, with the task's `starter/` copied in, `git init` and a commit named "start". Processes run on the host in a Windows Job Object, which caps memory and process count and lets us kill the whole tree. Acceptance tests run in a second copy, `...\check`, that holds only the frozen files plus the tests.
- **Later:** `DockerExecutor`, with the same `Executor`/`Proc` interface. `Dockerfile` and `proxy/` are TODO stubs.

`winjob.py` wraps the Win32 Job Object API (ctypes, stdlib only).
