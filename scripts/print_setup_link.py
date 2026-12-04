"""
Print the app's setup link (and a QR code) for a running server.

    python scripts/print_setup_link.py https://POD_ID-8000.proxy.runpod.net API_KEY

Scan the QR code with the iPhone camera and tap the banner, or copy the ayuintake:// link
on your Mac and use Paste in the app's Settings (Universal Clipboard). The link contains the
API key, so don't post it anywhere public.
"""
import sys
import urllib.parse


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    url, key = sys.argv[1].rstrip("/"), sys.argv[2]
    link = "ayuintake://configure?" + urllib.parse.urlencode({"url": url, "key": key})
    print(f"Server URL: {url}\nAPI key:    {key}\nSetup link: {link}\n")
    try:
        import qrcode
    except ImportError:
        print("(pip install qrcode to also print a QR code here)")
        return
    qr = qrcode.QRCode(border=2)
    qr.add_data(link)
    qr.make(fit=True)
    qr.print_ascii(invert=True)


if __name__ == "__main__":
    main()
