"""The dashboard shell (shell.py): which sites may be shown in a window. Run: ../venv/bin/python test_shell.py"""
import httpx, shell

U = "https://example.com/"
H = httpx.Headers

def test_no_headers_frameable():
    assert shell.frameable(H({}), U)[0]

def test_x_frame_options_refuses():
    assert not shell.frameable(H({"X-Frame-Options": "SAMEORIGIN"}), U)[0]
    assert not shell.frameable(H({"X-Frame-Options": "DENY"}), U)[0]

def test_frame_ancestors():
    assert not shell.frameable(H({"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'"}), U)[0]
    assert shell.frameable(H({"Content-Security-Policy": "frame-ancestors *"}), U)[0]
    # frame-ancestors wins over X-Frame-Options when it names us
    assert shell.frameable(H({"Content-Security-Policy": f"frame-ancestors https://{shell.DASH_HOST}:10000", "X-Frame-Options": "DENY"}), U)[0]
    # 'self' on another port of our own host is still another origin
    assert not shell.frameable(H({"Content-Security-Policy": "frame-ancestors 'self'"}), f"https://{shell.DASH_HOST}:8443/")[0]

if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"): f(); print("ok", name)
    print("all passed")
