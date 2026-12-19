import io


class DocumentValidationError(ValueError):
    pass


def extract_text_from_file(uploaded, config):
    filename = uploaded.filename or ""
    extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if extension not in {"txt", "pdf"}:
        raise ValueError("Only TXT and PDF files are supported.")
    data = uploaded.stream.read(config["MAX_UPLOAD_BYTES"] + 1)
    if not data or len(data) > config["MAX_UPLOAD_BYTES"]:
        raise ValueError("File is empty or exceeds the upload limit.")
    if extension == "txt":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError("TXT documents must use UTF-8 encoding.") from None
        if any(ord(char) < 32 and char not in "\t\r\n" for char in text):
            raise ValueError("TXT file contains unsupported binary content.")
        return text
    if not data.startswith(b"%PDF-"):
        raise ValueError("The uploaded file is not a valid PDF.")
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data), strict=True)
        if reader.is_encrypted or len(reader.pages) > config["MAX_PDF_PAGES"]:
            raise DocumentValidationError("Encrypted PDFs and PDFs exceeding the page limit are not supported.")
        parts, total = [], 0
        for page in reader.pages:
            part = page.extract_text() or ""
            total += len(part) + 1
            if total > config["MAX_TEXT_CHARS"]:
                raise DocumentValidationError("Document exceeds the text limit.")
            parts.append(part)
        return "\n".join(parts)
    except DocumentValidationError:
        raise
    except Exception:
        raise ValueError("Unable to read the PDF document.") from None


