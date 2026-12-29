from pathlib import Path
from weasyprint import HTML


def html_to_pdf(html_file, pdf_file):
    html_path = Path(html_file).resolve()
    pdf_path = Path(pdf_file).resolve()

    if not html_path.exists():
        raise FileNotFoundError(f"HTML file not found: {html_path}")

    HTML(filename=str(html_path)).write_pdf(str(pdf_path))

    print(f"PDF created successfully: {pdf_path}")


if __name__ == "__main__":
    html_to_pdf(
        "pitch.html",
        "output.pdf"
    )

