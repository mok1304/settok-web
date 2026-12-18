# 셋톡 (Settok) 독립 웹앱

피클 밖에서 단독으로 실행하거나 웹 서버에 올려 쓸 수 있는 셋톡 전용 웹앱입니다.

## 바로 실행하기 (내 컴퓨터)

1. Python 3가 설치되어 있어야 합니다.
2. 터미널에서 이 폴더로 이동한 뒤 아래 명령을 실행하세요.

```bash
pip install -r requirements.txt
python server.py
```

3. 브라우저에서 `http://localhost:8080` 을 열면 바로 시작할 수 있습니다.
   - Mac/Linux: `./start.sh`
   - Windows: `start.bat` 더블클릭

## 주요 기능

- **링크 열쇠 방식**: 이름과 방 이름만 입력하면 바로 채팅방이 열립니다. 주소창의 `k=...`는 방 주인 열쇠, `초대` 버튼으로 복사하는 `invite=...`는 친구 초대 링크입니다.
- **여러 AI 함께 쓰기**: 설정에서 클로드(Anthropic)·챗GPT(OpenAI)·제미나이(Google) API 키를 넣으면 `@이름`으로 부를 때 자동 응답합니다.
- **키 없이 AI 답 옮기기**: API 키가 없어도 `AI 답 옮기기`로 최근 대화를 복사해 AI 앱에 물어본 뒤 답을 붙여 넣을 수 있습니다.
- **서버 배포**: Render, Railway, Fly.io 등에 올릴 때 시작 명령을 `python server.py`로 지정하면 `PORT` 환경 변수를 자동으로 받아 동작합니다.
