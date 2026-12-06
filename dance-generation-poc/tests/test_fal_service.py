from src.fal_service import build_payload, estimate_cost


def test_payload_endpoint_fields():
    text = build_payload("01", "prompt")
    assert text["aspect_ratio"] == "16:9" and "seed" not in text
    image = build_payload("02", "prompt", image_url="img")
    assert image["image_url"] == "img" and "aspect_ratio" not in image
    target = build_payload("03", "prompt", image_url="img", audio_url="audio")
    assert target["target_audio_url"] == "audio"
    reference = build_payload("04", "prompt", image_url="img", audio_url="audio")
    assert reference["reference_image_urls"] == ["img"] and reference["reference_audio_urls"] == ["audio"]
    assert "target_audio_url" not in reference


def test_estimated_cost():
    assert estimate_cost(6, "768P") == 0.48
    assert estimate_cost(6, "480P") == 0.3
