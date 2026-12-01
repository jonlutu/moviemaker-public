"""ltx_graph.py — the two ComfyUI workflows of the LTX-2.5 draft recipe (copied and tidied from
the original benchmark script it was adapted from).

Stage 1  sample_graph(): half-size sampling -> latent upscale x2 -> second pass -> SaveLatent (video + audio)
Stage 2  decode_graph(): LoadLatent -> tiled VAE decode (temporal tile 256 / overlap 32) -> MP4 with sound
The two stages MUST run in two separate ComfyUI processes (decoding in the same process ran out of memory).
"""
NEGATIVE = "pc game, console game, video game, cartoon, childish, ugly"
MODELS = {
    "unet": "ltx-2.5-22b-distilled-Q8_0.gguf",
    "text_encoder": "gemma4-12b-with-proj-ltx-2.5-bf16.safetensors",
    "video_vae": "ltx-2.5-video-vae-bf16.safetensors",
    "audio_vae": "ltx-2.5-audio-vae-bf16.safetensors",
    "upscaler": "ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors",
}
SIGMAS_1 = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
SIGMAS_2 = "0.85, 0.7250, 0.4219, 0.0"
STEPS = 8 + 3                       # for the provenance record


def _nodes(table):
    return {name: {"class_type": kind, "inputs": inputs} for name, (kind, inputs) in table.items()}


def sample_graph(prompt, width, height, frames, seed, name, image=None, image_strength=0.7):
    """Stage 1. image = file name inside the input folder (first frame) or None."""
    p = {
        "unet": ("UnetLoaderGGUF", {"unet_name": MODELS["unet"]}),
        "clip": ("CLIPLoader", {"clip_name": MODELS["text_encoder"], "type": "ltxv", "device": "default"}),
        "vae": ("VAELoader", {"vae_name": MODELS["video_vae"]}),
        "avae": ("VAELoader", {"vae_name": MODELS["audio_vae"]}),
        "up": ("LatentUpscaleModelLoader", {"model_name": MODELS["upscaler"]}),
        "pos": ("CLIPTextEncode", {"clip": ["clip", 0], "text": prompt}),
        "neg": ("CLIPTextEncode", {"clip": ["clip", 0], "text": NEGATIVE}),
        "cond": ("LTXVConditioning", {"positive": ["pos", 0], "negative": ["neg", 0], "frame_rate": 24.0}),
        "evid": ("EmptyLTXVLatentVideo", {"width": width // 2, "height": height // 2, "length": frames, "batch_size": 1}),
        "eaud": ("LTXVEmptyLatentAudio", {"audio_vae": ["avae", 0], "frames_number": frames, "frame_rate": 24, "batch_size": 1}),
        "c1": ("LTXVConcatAVLatent", {"video_latent": ["evid", 0], "audio_latent": ["eaud", 0]}),
        "g1": ("LTXVDualCFGGuider", {"model": ["unet", 0], "positive": ["cond", 0], "negative": ["cond", 1],
                                     "video_cfg": 1.0, "audio_cfg": 1.0}),
        "n1": ("RandomNoise", {"noise_seed": seed}),
        "s1": ("KSamplerSelect", {"sampler_name": "euler_ancestral"}),
        "sg1": ("ManualSigmas", {"sigmas": SIGMAS_1}),
        "k1": ("SamplerCustomAdvanced", {"noise": ["n1", 0], "guider": ["g1", 0], "sampler": ["s1", 0],
                                         "sigmas": ["sg1", 0], "latent_image": ["c1", 0]}),
        "sep1": ("LTXVSeparateAVLatent", {"av_latent": ["k1", 0]}),
        "ups": ("LTXVLatentUpsampler", {"samples": ["sep1", 0], "upscale_model": ["up", 0], "vae": ["vae", 0]}),
        "c2": ("LTXVConcatAVLatent", {"video_latent": ["ups", 0], "audio_latent": ["sep1", 1]}),
        "g2": ("LTXVDualCFGGuider", {"model": ["unet", 0], "positive": ["cond", 0], "negative": ["cond", 1],
                                     "video_cfg": 1.0, "audio_cfg": 1.0}),
        "n2": ("RandomNoise", {"noise_seed": 42}),
        "s2": ("KSamplerSelect", {"sampler_name": "euler_ancestral"}),
        "sg2": ("ManualSigmas", {"sigmas": SIGMAS_2}),
        "k2": ("SamplerCustomAdvanced", {"noise": ["n2", 0], "guider": ["g2", 0], "sampler": ["s2", 0],
                                         "sigmas": ["sg2", 0], "latent_image": ["c2", 0]}),
        "sep2": ("LTXVSeparateAVLatent", {"av_latent": ["k2", 0]}),
        "sv": ("SaveLatent", {"samples": ["sep2", 0], "filename_prefix": "latents/%s-v" % name}),
        "sa": ("SaveLatent", {"samples": ["sep2", 1], "filename_prefix": "latents/%s-a" % name}),
    }
    if image:
        p["img"] = ("LoadImage", {"image": image})
        p["pre"] = ("LTXVPreprocess", {"image": ["img", 0], "img_compression": 18})
        p["iv1"] = ("LTXVImgToVideoInplace", {"vae": ["vae", 0], "image": ["pre", 0], "latent": ["evid", 0],
                                              "strength": float(image_strength), "bypass": False})
        p["iv2"] = ("LTXVImgToVideoInplace", {"vae": ["vae", 0], "image": ["pre", 0], "latent": ["ups", 0],
                                              "strength": 1.0, "bypass": False})
        p["c1"][1]["video_latent"] = ["iv1", 0]
        p["c2"][1]["video_latent"] = ["iv2", 0]
    return _nodes(p)


def decode_graph(name):
    """Stage 2. Expects <name>-v.latent and <name>-a.latent in the input folder."""
    return _nodes({
        "vae": ("VAELoader", {"vae_name": MODELS["video_vae"]}),
        "avae": ("VAELoader", {"vae_name": MODELS["audio_vae"]}),
        "lv": ("LoadLatent", {"latent": name + "-v.latent"}),
        "la": ("LoadLatent", {"latent": name + "-a.latent"}),
        # temporal tile 256 / overlap 32: smaller tiles gave a soft frame every second
        "dec": ("VAEDecodeTiled", {"samples": ["lv", 0], "vae": ["vae", 0], "tile_size": 256, "overlap": 32,
                                   "temporal_size": 256, "temporal_overlap": 32}),
        "adec": ("LTXVAudioVAEDecode", {"samples": ["la", 0], "audio_vae": ["avae", 0]}),
        "mk": ("CreateVideo", {"images": ["dec", 0], "audio": ["adec", 0], "fps": 24.0}),
        "save": ("SaveVideo", {"video": ["mk", 0], "filename_prefix": name, "format": "auto", "codec": "auto"}),
    })


def frames_for(seconds):
    """LTX frame counts are 8k+1 at 24 fps: 5 s -> 121."""
    return 8 * int(round(float(seconds) * 24 / 8.0)) + 1
