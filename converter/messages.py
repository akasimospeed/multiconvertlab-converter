TOO_BIG_UPLOAD = 'This file is bigger than 20 MB, the limit for our free converter.'
WRONG_TYPE_PDF = 'This file type can’t be turned into PDF here. Try a Word, Excel, PowerPoint or EPUB file.'
WRONG_TYPE_WORD = 'This isn’t a PDF file.'
TOO_MANY_PAGES = 'This PDF has more than 30 pages, the limit for our free converter. Split it first with our Split PDF tool.'
PROTECTED = 'This file is protected with a password, so it can’t be converted here.'
UNREADABLE = 'We can’t read this file. It may be damaged.'
TOO_BIG_MEMORY = 'This file is too big for our free converter. Try a smaller file.'
TIMEOUT = 'This file took too long to convert. Try a smaller file.'
BUSY = 'The converter is busy. Try again in a minute.'
RATE = 'You’ve converted a lot of files. Try again in an hour.'
ORIGIN = 'This converter only works from multiconvertlab.com.'
UPLOAD_SLOW = 'The upload took too long. Check your connection and try again.'
GONE = 'This file is no longer on the server. Please convert it again.'


class ConvertError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.message = message
        self.status = status
