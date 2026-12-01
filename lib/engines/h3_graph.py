"""h3_graph.py — builds the ComfyUI workflow ("API format" graph) for one MiniMax H3 take.

Pure function, no network: build(plan, prompt, seed) -> {node name: {"class_type", "inputs"}}.
Used by h3_runpod.py (and later by an H3-local engine). Node inputs were read from
ComfyUI commit 7ad7adb, comfy_extras/nodes_minimax_h3.py, and the official workflow templates.

plan (made by the engine's plan()):
    mode       "text" | "first" (FL2VA: the still is the first frame) | "reference" (Ref2VA)
    width, height, frames, steps
    model, turbo_lora, shift (video, audio), realism (0 = off, else LoRA strength)
    slots      files that are uploaded with the job: [{"kind": "image"|"audio", "file": "ref_1.jpg", …}]
               order matters: the 1st image is <Picture 1>, the 1st audio is <Audio 1>.
"""
import config


def node(class_type, **inputs):
    return {"class_type": class_type, "inputs": inputs}


def build(plan, prompt, seed):
    h3 = config.H3
    g = {
        "unet": node("UNETLoader", unet_name=plan["model"], weight_dtype="default"),
        "turbo": node("LoraLoaderModelOnly", model=["unet", 0], lora_name=plan["turbo_lora"], strength_model=1.0),
        "clip": node("CLIPLoader", clip_name=h3["text_encoder"], type="minimax", device="default"),
        "vae": node("VAELoader", vae_name=h3["video_vae"]),
        "avae": node("VAELoader", vae_name=h3["audio_vae"]),
    }
    model = "turbo"
    if plan.get("realism"):
        g["real"] = node("LoraLoaderModelOnly", model=[model, 0], lora_name=h3["realism_lora"],
                         strength_model=float(plan["realism"]))
        model = "real"
    if tuple(plan["shift"]) != tuple(h3["default_shift"]):
        # the turbo LoRA was trained with its own sigma shift: sample with the same one
        g["shift"] = node("MiniMaxH3SigmaShift", model=[model, 0], shift_video=float(plan["shift"][0]),
                          shift_audio=float(plan["shift"][1]))
        model = "shift"

    size = {"width": plan["width"], "height": plan["height"], "length": plan["frames"]}
    images = [s for s in plan.get("slots") or [] if s["kind"] == "image"]
    audios = [s for s in plan.get("slots") or [] if s["kind"] == "audio"]
    if plan["mode"] == "reference":
        cond = dict(size, clip=["clip", 0], vae=["vae", 0], audio_vae=["avae", 0], prompt=prompt,
                    ref_image_size="match")              # "match" = how the turbo LoRA was trained
        for i, s in enumerate(images):
            g["img%d" % (i + 1)] = node("LoadImage", image=s["file"])
            cond["ref_images.ref_image_%d" % i] = ["img%d" % (i + 1), 0]
        for i, s in enumerate(audios):
            g["aud%d" % (i + 1)] = node("LoadAudio", audio=s["file"])
            cond["ref_audios.ref_audio_%d" % i] = ["aud%d" % (i + 1), 0]
        g["cond"] = node("MiniMaxH3ReferenceToVideo", **cond)
    else:
        cond = dict(size, clip=["clip", 0], vae=["vae", 0], prompt=prompt)
        if plan["mode"] == "first" and images:
            g["img1"] = node("LoadImage", image=images[0]["file"])
            cond["first_frame"] = ["img1", 0]
        g["cond"] = node("MiniMaxH3ImageToVideo", **cond)

    g.update({
        "guide": node("BasicGuider", model=[model, 0], conditioning=["cond", 0]),
        "sampler": node("KSamplerSelect", sampler_name=h3["sampler"]),
        "sigmas": node("BasicScheduler", model=[model, 0], scheduler=h3["scheduler"], steps=int(plan["steps"]), denoise=1.0),
        "noise": node("RandomNoise", noise_seed=int(seed)),
        "sample": node("SamplerCustomAdvanced", noise=["noise", 0], guider=["guide", 0], sampler=["sampler", 0],
                       sigmas=["sigmas", 0], latent_image=["cond", 1]),
        "decode": node("VAEDecode", samples=["sample", 0], vae=["vae", 0]),
        "decode_audio": node("VAEDecodeAudio", samples=["sample", 0], vae=["avae", 0]),
        "video": node("CreateVideo", images=["decode", 0], audio=["decode_audio", 0], fps=float(h3["fps"])),
        "save": node("SaveVideo", video=["video", 0], filename_prefix="mm", format="auto", codec="auto"),
    })
    return g


def frames_for(seconds):
    """H3 frame counts sit on a 17k+5 grid at 24 fps: 5 s -> 124 frames (5.17 s)."""
    n = max(5, int(round(float(seconds) * config.H3["fps"])))
    while n % 17 != 5:
        n += 1
    return n
