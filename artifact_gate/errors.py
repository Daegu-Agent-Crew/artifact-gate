"""artifact-gate 오류 종류."""


class InputError(Exception):
    """입력(선언 파일·옵션·경로)이 잘못되어 검수를 시작할 수 없는 경우. 종료 코드 2."""
