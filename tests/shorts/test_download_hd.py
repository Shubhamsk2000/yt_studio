import pytest

from shorts.config import Config


def test_download_requires_hd():
    from shorts.stages.download import DownloadError, require_hd, short_side

    cfg = Config()
    assert short_side({"width": 1080, "height": 1920}) == 1080
    require_hd({"requested_formats": [{"vcodec": "vp9", "width": 1920, "height": 1080}, {"vcodec": "none"}]}, cfg)
    require_hd({"vcodec": "avc1", "width": 720, "height": 1280}, cfg)  # a vertical 720p source is HD
    with pytest.raises(DownloadError, match="only offered 360p"):
        require_hd({"vcodec": "avc1", "width": 640, "height": 360,
                    "formats": [{"vcodec": "avc1", "width": 640, "height": 360}]}, cfg)
