"""Run the public upload and OCR flow against a deployed URL."""
import json
import sys
import urllib.request
from urllib.error import HTTPError
import uuid


def fixture():
    contents = b"BT /F1 24 Tf 56 740 Td (SYNTHETIC MARKSHEET) Tj 0 -45 Td (Student Name: Mira Demo) Tj 0 -45 Td (Date of Birth: 12/03/2007) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(contents) + contents + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n" % index + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
    return bytes(pdf)


def request(url, data=None, headers=None):
    req = urllib.request.Request(url, data, headers or {})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read()


def post(base, path, payload):
    return json.loads(request(base + path, json.dumps(payload).encode(),
                              {"Content-Type": "application/json"}))


def main():
    base = sys.argv[1].rstrip("/")
    assert b"Upload for OCR" in request(base + "/")
    assert json.loads(request(base + "/health"))["status"] == "ok"
    upload = json.loads(request(base + "/presign?type=application%2Fpdf"))
    boundary = uuid.uuid4().hex
    body = bytearray()
    for key, value in upload["fields"].items():
        body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="demo.pdf"\r\nContent-Type: application/pdf\r\n\r\n'.encode())
    body.extend(fixture())
    body.extend(f"\r\n--{boundary}--\r\n".encode())
    request(upload["url"], bytes(body), {"Content-Type": f"multipart/form-data; boundary={boundary}", "Origin": base})
    try:
        result = post(base, "/ocr", {"key": upload["key"]})
        assert result["fields"]["name"] == "Mira Demo", result
        assert result["fields"]["dob"] == "12/03/2007", result
        fields = result["fields"]
        print("Textract extraction verified.")
    except HTTPError as error:
        assert error.code == 503 and json.load(error)["use_browser_ocr"]
        fields = {"name": "Mira Demo", "dob": "12/03/2007"}
        print("Cloud OCR subscription unavailable. Browser fallback signal verified.")
    first = {"type": "Marksheet", **fields}
    second = {"type": "Income certificate", "name": "Mina Demo", "issue": "2022-06-15"}
    findings = post(base, "/analyze", {"documents": [first, second]})
    assert len(findings["findings"]) == 2, findings
    print("Live page, health, private PDF upload, and two findings verified.")
    for language, locale, mode in (("en", "en-IN", "polly"), ("hi", "hi-IN", "polly"), ("kn", "kn-IN", "browser")):
        result = post(base, "/speak", {"language": language, "count": 2, "issues": ["name", "issue"]})
        assert (result["locale"], result["mode"]) == (locale, mode), result.get("note", result["locale"])
        assert result["text"] and (mode != "polly" or result["audio"])
        print(f"{locale}: {mode} verified.")


if __name__ == "__main__":
    main()
