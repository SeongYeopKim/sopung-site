# sopung-site

「소풍」 앱이 받는 날씨·축제 파일과 소개·개인정보처리방침 쪽. 이 폴더의 내용을 통째로 공개 저장소의 맨 위에 복사한다. 공개 저장소이므로 비밀값·비공개 내용을 넣지 않는다.

## 지금 상태 (2026-12-29)
https://github.com/SeongYeopKim/sopung-site 에 올렸고 `https://seongyeopkim.github.io/sopung-site/v1/daily.json`이 열린다. 처리방침은 `https://seongyeopkim.github.io/sopung-site/privacy.html`이다. 스토어에 제출하는 날 「시행일」을 그날 날짜로 바꿔 다시 올린다.

## 올리는 순서
1. data.go.kr에서 세 API를 활용신청한다: 기상청 단기예보(15084084), 한국관광공사 국문 관광정보(15101578), 영문 관광정보(15101753).
2. `store/privacy-policy.md`와 `store/privacy-policy-en.md`의 빈칸(문의 메일, 시행일)을 채우고 `python3 tools/make_privacy.py`로 `docs/privacy.html`을 만든다. html은 직접 고치지 않는다.
3. GitHub에 공개 저장소(예: `sopung-site`)를 만들고 이 폴더의 내용을 올린다(`.github` 폴더 포함).
4. Settings → Secrets and variables → Actions에 `DATA_GO_KR_KEY`를 넣는다.
5. Settings → Pages → Source를 **GitHub Actions**로 둔다.
6. Actions → daily → Run workflow. 끝나면 `https://<계정>.github.io/<저장소>/v1/daily.json`이 열리는지 본다.
7. 앱을 `--dart-define=DAILY_DATA_URL=<6의 주소>`, `--dart-define=PRIVACY_POLICY_URL=https://<계정>.github.io/<저장소>/privacy.html`로 빌드한다.

## 알아 둘 것
- 한 번에 10분쯤 걸린다. GitHub 서버에서는 공공데이터 응답이 느리다.
- 05:40·17:40(한국 시간)에 돈다. GitHub의 예약 실행은 늦어질 수 있다. 저장소에 60일 동안 활동이 없으면 예약이 꺼질 수 있다.
- 날씨를 하나도 받지 못하면 파일을 바꾸지 않고 작업이 실패한다(아직 쓸 수 있는 날씨가 지워지지 않게). 축제나 일부 지역 날씨만 실패하면 성공한 것만 싣고 경고를 남긴다.
- `places.json`은 앱 저장소의 `tools/make_places.py`가 만든다. 코스가 바뀌면 다시 복사한다.
