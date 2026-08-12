import pytest
import responses

from apps.tenders.models import Tender, TenderDocument
from apps.tenders.services import download_document

pytestmark = pytest.mark.django_db


def _doc(eis_source, url="https://example.com/tz.pdf"):
    tender = Tender.objects.create(source=eis_source, external_id="T1", title="t")
    return TenderDocument.objects.create(tender=tender, url=url, title="TZ")


@responses.activate
def test_download_document_stores_file(eis_source):
    doc = _doc(eis_source)
    responses.add(
        responses.GET, doc.url, body=b"%PDF-1.4 fake content",
        content_type="application/pdf", status=200,
    )
    assert download_document(doc) is True
    doc.refresh_from_db()
    assert doc.is_downloaded is True
    assert doc.file_size == len(b"%PDF-1.4 fake content")
    assert doc.content_type == "application/pdf"
    assert doc.file.read() == b"%PDF-1.4 fake content"
    doc.file.delete(save=False)  # cleanup


@responses.activate
def test_download_document_records_error_on_failure(eis_source):
    doc = _doc(eis_source, url="https://example.com/missing.pdf")
    responses.add(responses.GET, doc.url, status=404)
    assert download_document(doc) is False
    doc.refresh_from_db()
    assert doc.is_downloaded is False
    assert doc.download_error


@responses.activate
def test_download_uses_real_title_as_filename(eis_source):
    # EIS filestore URLs end in 'file.html'; the real name lives in the title.
    doc = _doc(eis_source, url="https://zakupki.gov.ru/44fz/filestore/.../file.html?uid=ABC")
    doc.title = "Обоснование НМЦК.xlsx"
    doc.save()
    responses.add(responses.GET, doc.url, body=b"data", status=200)
    assert download_document(doc) is True
    doc.refresh_from_db()
    assert doc.file.name.endswith(".xlsx")
    assert "file.html" not in doc.file.name
    doc.file.delete(save=False)


@responses.activate
def test_identical_content_is_deduplicated(eis_source):
    """EIS republishes the same file per amendment; identical bytes = one doc."""
    tender = Tender.objects.create(source=eis_source, external_id="T9", title="t")
    first = TenderDocument.objects.create(
        tender=tender, url="https://example.com/v1/file.html", title="TZ.docx"
    )
    second = TenderDocument.objects.create(
        tender=tender, url="https://example.com/v2/file.html", title="TZ.docx"
    )
    responses.add(responses.GET, first.url, body=b"same bytes", status=200)
    responses.add(responses.GET, second.url, body=b"same bytes", status=200)

    assert download_document(first) is True
    assert download_document(second) is False  # duplicate, dropped

    assert TenderDocument.objects.filter(tender=tender).count() == 1
    kept = TenderDocument.objects.get(tender=tender)
    assert kept.content_hash
    kept.file.delete(save=False)


@responses.activate
def test_revised_document_is_kept(eis_source):
    """Same name but different bytes is a revision — both are kept."""
    tender = Tender.objects.create(source=eis_source, external_id="T10", title="t")
    first = TenderDocument.objects.create(
        tender=tender, url="https://example.com/a/file.html", title="Doc.docx"
    )
    second = TenderDocument.objects.create(
        tender=tender, url="https://example.com/b/file.html", title="Doc.docx"
    )
    responses.add(responses.GET, first.url, body=b"version one", status=200)
    responses.add(responses.GET, second.url, body=b"version two, revised", status=200)

    assert download_document(first) is True
    assert download_document(second) is True
    assert TenderDocument.objects.filter(tender=tender).count() == 2
    for doc in TenderDocument.objects.filter(tender=tender):
        doc.file.delete(save=False)


@responses.activate
def test_download_document_respects_size_limit(eis_source, settings):
    settings.DOCUMENT_MAX_BYTES = 10
    doc = _doc(eis_source, url="https://example.com/big.pdf")
    responses.add(responses.GET, doc.url, body=b"x" * 50, status=200)
    assert download_document(doc) is False
    doc.refresh_from_db()
    assert doc.is_downloaded is False
    assert "exceeds" in doc.download_error
