# macOS backend release procedure

This procedure upgrades the existing per-user backend on its authorized macOS
host. It is not a general-purpose installer. The operator must explicitly
authorize each deployment and confirm that the network boundary is trusted.
The backend binds to all interfaces in this deployment; bearer authentication
does not encrypt traffic. Do not proceed unless an external trusted network or
firewall restricts access. This native-only procedure keeps Phonon disabled;
the separately authorized activation procedure is
[phonon-enablement.md](phonon-enablement.md).

## Service identities and scope

- Production backend: `com.codeomega.texttospeech`
- Prototype backend being retired: `com.example.private-speech-studio-prototype`
- Legacy custom Ollama server agent to quarantine for native-only deployments:
  `com.example.private-speech-studio-phonon`
- Vendor-managed Ollama agent, left untouched by this procedure:
  `com.ollama.ollama`
- Release root: `$HOME/.local/share/texttospeech/releases`
- Environment root: `$HOME/.local/share/texttospeech/environments`
- Production port: `8000`

Only replace the backend. Preserve the existing UI proxy, credential files,
Ollama installation and model assets, and all other data. For this native-only
procedure, disable and quarantine only the legacy custom Ollama launch agent;
do not delete model data or stop/rename the vendor-managed Ollama service.
The UI proxy uses `127.0.0.1:8000` and should continue to reach the production
backend after cutover. The prototype's source and runtime files are retained
for later cleanup; keep its launch agent disabled and plist quarantined.

## Prepare and qualify a release

1. Resolve the full commit SHA from the approved release branch and verify that
   the source checkout is clean. Run the backend test suite. Record the SHA;
   never deploy a moving branch name.
2. On the target, verify the host is supported macOS on Apple Silicon, Python
   3.11+, `uv`, `/usr/bin/say`, the required voices, and the configured FFmpeg
   executable. Confirm the production credential path is a regular, owned
   mode-`0600` file without reading or printing its contents. Do not proceed if
   readiness prerequisites fail.
3. Confirm the exact launchd labels, the current listener on port 8000, and the
   current UI proxy target. Do not identify services by process name or port
   alone. Stop if the target labels or paths differ from those above.
4. Create a new, unique release directory named with the full commit SHA and
   transfer only the checked-out `backend/` tree into it. Never overwrite an
   existing release. Create a new per-release Python environment; do not
   replace the existing shared or prototype environments.
5. Run `prerequisites.py --json` from the staged backend with the protected
   credential-file path, `TTS_DEFAULT_BACKEND=macos-say`, loopback binding,
   and a free staging port such as `8001`. Review every diagnostic.
6. Create the locked environment through `setup.py` using a new destination
   under the environment root. First review its plan, destination, blockers,
   and exact plan ID; only then accept that plan ID. Stop on a blocked,
   incomplete, stale, or failed result.
7. Start the staged app temporarily on `127.0.0.1:8001` using the new
   environment and the protected credential file. Verify `/healthz`,
   `/readyz`, rejection of an unauthenticated API request, and one authenticated
   synthetic WAV speech request. The verifier must read the key inside its
   process, send it only to loopback, and report only status/content checks.
   Keep generated audio and logs temporary; never put tokens in arguments,
   shell history, logs, or this repository. Stop the exact staging process and
   verify port 8001 is free.

## Prepare the cutover

1. Create a private backup directory under the release root with mode `0700`.
   Copy the current production and legacy custom Ollama plists into it with
   mode `0600`. If the prototype plist is still in `LaunchAgents`, copy it
   too; if it is already quarantined, leave its existing private backup
   untouched. Do not copy or modify the vendor-managed Ollama plist.
   Include the full commit SHA and timestamp in the directory name. Do not
   back up credential contents, model data, or generated audio.
2. Prepare a replacement for the production plist without changing its label.
   Set `ProgramArguments` to the new environment's Python and `-m app.main`,
   set `WorkingDirectory` to the staged release's `backend/`, and preserve the
   existing protected `TTS_API_KEY_FILE`, `PATH`, and verified FFmpeg setting.
   Require `TTS_AUTH_ENABLED=true`, `TTS_DEFAULT_BACKEND=macos-say`,
   `TTS_PHONON_ENABLED=false`, `TTS_HOST=0.0.0.0`, and `TTS_PORT=8000`.
   Remove Phonon server, model, quantization, thread, and approval settings;
   retain only `TTS_PHONON_ENABLED=false` if the flag is explicit. Also remove
   `TTS_VIBEVOICE_*`, `HF_HOME`, and `HF_HUB_CACHE` entries; do not introduce
   model/voice approvals as part of this release.
3. Keep `RunAtLoad` and `KeepAlive` enabled for the production service. Write
   the replacement atomically with owner-only permissions, then validate it
   with `plutil -lint` and inspect only its label, executable path, working
   directory, and non-secret settings. Never print environment values for
   credential or approval file paths.
4. Reconfirm the trusted network boundary before cutover. If the restriction
   cannot be verified or the user/operator withdraws approval, do not expose
   the all-interface listener; leave the active service unchanged and stop.

## Cut over and verify

1. Keep
   `gui/$(id -u)/com.example.private-speech-studio-prototype` disabled and
   absent. If it is unexpectedly loaded, disable and boot out only that exact
   label, then use a bounded wait. Move its plist only if it remains in
   `LaunchAgents`; otherwise leave the existing quarantine and backup
   untouched.
2. Disable and boot out only
   `gui/$(id -u)/com.example.private-speech-studio-phonon`. Use a bounded wait
   and confirm that exact label is absent before proceeding. Move only its
   plist to the private backup directory with a `.quarantined` suffix (not
   `.plist`). Do not stop or alter the UI proxy, or delete Ollama/model data.
3. Boot out the existing
   `gui/$(id -u)/com.codeomega.texttospeech` and wait for that exact label to
   disappear. If the label is disabled, enable only that exact label. Bootstrap
   the validated production plist and wait up to 30 seconds for it to report a
   running PID and for the port-8000 listener to appear. Require the launchd PID
   to be the only PID listening on port 8000. Verify `ps -p <PID> -o command=`
   contains `-m app.main`, and `lsof -a -p <PID> -d cwd` reports the staged
   release's `backend/` directory. Do not compare the `ps` executable text to
   the venv's `bin/python` path: macOS may display a different interpreter name
   for that symlink, falsely rejecting a healthy listener. If a check fails,
   report the failed predicate and numeric PIDs before rollback; do not suppress
   the underlying check detail.
4. With listener identity established in step 3, check `/healthz` and
   `/readyz`. Repeat the unauthenticated-rejection and authenticated synthetic
   WAV checks through loopback. Confirm the UI proxy still targets
   `127.0.0.1:8000`.
5. Record the full deployed SHA, readiness and smoke-check outcomes, and
   private backup directory. Do not record credentials, private model paths,
   request text other than the synthetic probe, or generated audio.

## Rollback

On any failed check, stop the cutover. Boot out only the new production label
and restore its previous plist from the private backup, explicitly retaining
`TTS_PHONON_ENABLED=false`. Do not restore or re-enable the prototype or
legacy custom Ollama launch agents. Confirm `/readyz` before declaring
rollback complete. If any exact-label wait or restore fails, stop and report
the remaining service state; never use a wildcard, broad `kill`, or port-only
process termination.

After a successful native-only deployment, keep the prototype and legacy
custom Ollama labels disabled and their plists quarantined for the agreed
rollback window. Leave the vendor-managed Ollama service untouched. Remove
neither model data nor the backup until an operator separately authorizes
cleanup.
