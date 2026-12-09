import sys


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        return 2
    from pdf2docx import Converter

    cv = Converter(argv[1])
    try:
        cv.convert(argv[2])
    finally:
        cv.close()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
