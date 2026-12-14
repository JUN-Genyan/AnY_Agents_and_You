"""Render device links for interactive CLI sessions only."""
import qrcode


def print_qr(url):
    qr = qrcode.QRCode(border=4)
    qr.add_data(url)
    qr.make()
    qr.print_ascii(invert=True)
