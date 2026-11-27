# 구조도

## 목적

이 저장소는 UE 5.7 프로젝트 `Test` 로, 실제 공간(dt-space)의 도면 YAML 하나를 원본으로 블렌더에서 건축 마감 부품을 모델링하고
언리얼 에디터 Python 으로 임포트·배치해 Level Instance 기반 레벨을 만드는 흐름을 시험한다. 문·창은 여닫을 수 있게 문짝·창짝을
경첩·레일 피벗으로 나누지만, 여닫는 게임 로직은 아직 없다.

아래 구조도는 현재 구조의 Mermaid 원본이다. 구조를 바꾸는 계획은 이 원본에서 바뀐 곳을 칠해 그리고, 구현이 끝나면
여기를 갱신한다. `.svg` 는 원본 옆에 렌더한 결과물이다.

## 구조도

### c4/

- [c4/overview.md](c4/overview.md): 도면에서 레벨까지 (C4 컨테이너)
- [c4/level-components.md](c4/level-components.md): L_DTSpace 레벨 구성 (C4 컴포넌트)
