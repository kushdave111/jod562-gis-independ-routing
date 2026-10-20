import xml.etree.ElementTree as ET
import zipfile


def docx_to_text(docx_path):
    with zipfile.ZipFile(docx_path) as z:
        xml_content = z.read("word/document.xml")
        tree = ET.fromstring(xml_content)

        # XML namespaces in docx

        paragraphs = []
        for p in tree.iter(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"
        ):
            texts = [
                node.text
                for node in p.iter(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
                )
                if node.text
            ]
            if texts:
                paragraphs.append("".join(texts))
            else:
                paragraphs.append("")
        return "\n".join(paragraphs)


if __name__ == "__main__":
    text = docx_to_text("Live Traffic API Technical Requirements.md")
    with open("extracted_requirements.txt", "w", encoding="utf-8") as f:
        f.write(text)
    print(f"Extracted {len(text)} characters.")
