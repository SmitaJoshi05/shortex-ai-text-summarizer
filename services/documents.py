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
    from pypdf import PdfReader, apply_configuration
    try:
        # Limits apply to this extraction context, not global parser settings.
        with apply_configuration(
            maximum_declared_stream_length=8 * 1024**2,
            array_based_stream_maximum_output_length=8 * 1024**2,
            **{name + "_maximum_output_length": 8 * 1024**2
               for name in ("zlib", "lzw", "run_length", "jbig2", "brotli", "ascii85")},
            stream_decoding_work_maximum_length=16 * 1024**2,
            stream_parsing_work_maximum_count=150_000,
            array_maximum_element_count=10_000,
            dictionary_maximum_element_count=10_000,
            page_tree_maximum_entries=1_000,
            page_tree_maximum_depth=32,
            page_tree_maximum_page_entries=50_000,
            xform_maximum_invocations_per_extraction=256,
            jbig2dec_binary=None,
            disable_legacy_handling=True,
        ):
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


