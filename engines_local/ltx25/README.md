# LTX-2.5 local drafts (free) — the runner

Optional local engine: makes free low-resolution draft clips with LTX-2.5 in a separate ComfyUI process.

| File | What it is |
|---|---|
| `ltx_runner.py` | Makes ONE clip: lock → wait until the machine is quiet → sample → decode → always stop its ComfyUI. |
| `ltx_graph.py` | The two ComfyUI workflows (stage 1 sampling, stage 2 decoding) and the model file names. |
| `paths.yaml` | Tells the test ComfyUI where the LTX models are (`/path/to/models/ltx25`; edit it). |
| `work/` | Scratch folder (inputs, latents, logs, job files). Git-ignored; safe to delete when no draft is running. |

Hard rules (all enforced in `ltx_runner.py`):
- Starts only when: ≥ 62 GB memory free (a clip needs up to 44 GB, and 15 GB must always stay free; the bench
  script's 50 GB was too little), the podman container named by `LTX_LLM_CONTAINER` (the large local LLM) not present, nothing listening on
  `:8188` (production ComfyUI) and `:8198` free. Otherwise it waits (default 20 minutes) and says why.
- A watchdog stops the test ComfyUI when free memory falls under 15 GB.
- Sampling and decoding run in two separate ComfyUI processes; decode uses temporal tile 256 / overlap 32.
- Only the ComfyUI it started itself is ever stopped (matched by `--port 8198` + its own output folder).
- Never name an environment variable `TEMP`.

Try it by hand (starts nothing, only reports):
```bash
cd engines_local/ltx25
echo '{"name":"t1","prompt":"a quiet street at dawn","width":896,"height":512,"frames":121,"seed":1}' > /tmp/ltxjob.json
python3 -I ltx_runner.py --job /tmp/ltxjob.json --dry-run
```
