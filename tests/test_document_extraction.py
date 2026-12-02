"""PDF阅读顺序、扫描件分流和资源边界回归。"""

import pymupdf
import pytest

from embkb.documents.document import ScannedPdfError, load_and_split_document
from embkb.core.paths import PROJECT_ROOT

# 固化的小样本：不依赖可变语料库，语料增删不会把这些回归带崩
FIXTURES = PROJECT_ROOT / "test_files" / "corpus_fixtures"


def test_can_figure_labels_stay_with_the_figure_before_the_next_section():
    with pymupdf.open(FIXTURES / "rm0008_p672_can_figure.pdf") as page:
        chunks = load_and_split_document(page.tobytes(), "manual-page.pdf")
    figure = [chunk for chunk in chunks if chunk.level == 3 and "Figure 234. CAN frames" in chunk.text]
    assert figure
    assert any("EOF" in chunk.text and "CRC" in chunk.text and "Ack" in chunk.text for chunk in figure)


def test_image_only_pdf_still_requests_multimodal_processing():
    with pymupdf.open() as document:
        document.new_page()
        data = document.tobytes()
    with pytest.raises(ScannedPdfError):
        load_and_split_document(data, "scan.pdf")


def test_existing_schematic_does_not_become_an_ordinary_text_document():
    content = (FIXTURES / "schematic_12v_module.pdf").read_bytes()
    with pytest.raises(ScannedPdfError):
        load_and_split_document(content, "schematic.pdf")


def test_encrypted_pdf_returns_an_actionable_error():
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72,72), "A technical paragraph with enough readable text for extraction.")
        data = document.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader")
    with pytest.raises(ValueError, match="先解密"):
        load_and_split_document(data, "scan.pdf")


def test_selected_pages_limit_applies_to_selected_pages_not_the_whole_manual(monkeypatch):
    from embkb.documents import multimodal
    with pymupdf.open() as document:
        for _ in range(3): document.new_page()
        content = document.tobytes()
    monkeypatch.setattr(multimodal.settings,"mimo_max_pages",1)
    assert len(list(multimodal.pdf_to_images(content,dpi=20,pages=[3]))) == 1
    with pytest.raises(ValueError): list(multimodal.pdf_to_images(content,dpi=20,pages=[4]))
    with pytest.raises(ValueError): list(multimodal.pdf_to_images(content,dpi=20))


def test_multimodal_does_not_publish_empty_or_truncated_outputs():
    from types import SimpleNamespace
    from embkb.documents.multimodal import describe_image
    class Client:
        def __init__(self,reason,text):
            self.calls = []
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
            self.reason,self.text = reason,text
        def create(self,**options):
            self.calls.append(options)
            return SimpleNamespace(choices=[SimpleNamespace(finish_reason=self.reason,message=SimpleNamespace(content=self.text))])
    empty = Client("stop","")
    with pytest.raises(ValueError,match="正文"): describe_image(b"image",client=empty)
    assert empty.calls[0]["extra_body"]["thinking"]["type"] == "disabled"
    truncated = Client("length","partial")
    with pytest.raises(ValueError,match="截断"): describe_image(b"image",client=truncated)
    assert len(truncated.calls)==2


def test_long_multimodal_page_is_split_without_losing_late_parameters(monkeypatch):
    from embkb.documents import multimodal
    from embkb.documents.document import _multimodal_chunks
    text = ("# 原理图\n普通元件说明。\n"+"元件参数及连接关系。"*200)+"\n最终分辨率为11PPR。"
    monkeypatch.setattr(multimodal,"describe_pdf_pages",lambda _: [text])
    chunks = _multimodal_chunks(b"source","schematic.pdf")
    leaves = [chunk for chunk in chunks if chunk.level==3]
    assert len(leaves)>1 and all(len(chunk.text)<1000 for chunk in leaves)
    assert any("11PPR" in chunk.text for chunk in leaves)
    assert all(chunk.page_start==chunk.page_end==1 for chunk in chunks)


def _repetitive_pdf(pages: int = 4) -> bytes:
    """每页正文只差页码数字：模板行检测的归一化会把它们并成同一行，最容易判错。"""
    with pymupdf.open() as document:
        for page_no in range(1, pages + 1):
            page = document.new_page()
            page.insert_text((50, 40), "某公司内部技术手册 · 机密", fontsize=9, fontname="china-s")
            page.insert_text((500, 800), f"第 {page_no} 页", fontsize=9, fontname="china-s")
            top = 90
            page.insert_text((50, top), f"第{page_no}章 时序", fontsize=14, fontname="china-s")
            for row in range(1, 7):
                top += 22
                page.insert_text(
                    (50, top),
                    f"这是第{page_no}页第{row}段正文，讲寄存器写入后中断响应的时序要求。",
                    fontsize=11, fontname="china-s",
                )
        return document.tobytes()


def test_boilerplate_cleanup_backs_off_instead_of_eating_the_body():
    """清理量异常时整段放弃清理：宁可留下页眉，也不能把正文删光后报「内容过薄」。"""
    chunks = load_and_split_document(_repetitive_pdf(), "repetitive.pdf")
    joined = "".join(chunk.text for chunk in chunks)
    assert "寄存器写入后中断响应" in joined
    assert any(chunk.page_start == 2 for chunk in chunks if chunk.level == 3)
