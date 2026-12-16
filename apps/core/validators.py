from django.core.exceptions import ValidationError

ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024
ATTACHMENT_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp", "pdf", "txt", "log", "md", "zip", "csv", "json", "mp4", "mov"}


def get_attachment(request, name="attachment"):
    """Return (file_or_None, error_message_or_None) for an optional uploaded attachment."""
    f = request.FILES.get(name)
    if not f:
        return None, None
    try:
        validate_attachment(f)
    except ValidationError as e:
        return None, e.messages[0]
    return f, None


def validate_attachment(f):
    ext = f.name.rsplit(".", 1)[-1].lower() if "." in f.name else ""
    if ext not in ATTACHMENT_EXTENSIONS:
        raise ValidationError(f"Files of type .{ext or '?'} can't be attached. Allowed: {', '.join(sorted(ATTACHMENT_EXTENSIONS))}.")
    if f.size > ATTACHMENT_MAX_BYTES:
        raise ValidationError("Attachments can be at most 20 MB.")
