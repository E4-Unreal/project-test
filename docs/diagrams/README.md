# 구조도

## 목적

이 저장소는 UE 5.7 프로젝트 `Test` 와, 현실 공간을 언리얼 레벨로 옮기는 범용 파이프라인(`levelbuilder/`)을 담는다.
사용자는 실측 수치와 사진만 내고, Claude 가 공간 폴더(`spaces/<id>/`: 기록·도면·설정·검사 기준)를 쓰며, 나머지는
스크립트가 한다(블렌더 부품 모델링 → 언리얼 Level Instance 레벨 → 검사 → 촬영). 어떤 방이든 같은 흐름으로 옮기는 것이
목표이고, 첫 공간은 dt-space 다. 레벨 조립은 언리얼 플러그인 `LevelBuilder`(`Test/Plugins/LevelBuilder`)가 한다: 고정 건물은
Packed Level Actor, 문·창은 계약(`ILevelBuilderOpening`)으로 여닫는 블루프린트 액터다. 입력·상호작용 같은 게임 로직은 아직 없다.

아래 구조도는 현재 구조의 Mermaid 원본이다. 구조를 바꾸는 계획은 이 원본에서 바뀐 곳을 칠해 그리고, 구현이 끝나면
여기를 갱신한다. `.svg` 는 원본 옆에 렌더한 결과물이다.

## 구조도

### c4/

- [c4/overview.md](c4/overview.md): 현실 공간에서 레벨까지 (C4 컨테이너)
- [c4/level-components.md](c4/level-components.md): 공간 레벨 구성 (C4 컴포넌트)
- [c4/levelbuilder-modules.md](c4/levelbuilder-modules.md): LevelBuilder 플러그인 모듈 (C4 컴포넌트)
- [c4/opening-blueprint.md](c4/opening-blueprint.md): 문·창 BP 컴포넌트 구성 (C4 컴포넌트)

### sequence/

- [sequence/new-space.md](sequence/new-space.md): 새 공간 하나를 옮기는 순서 (역할별)
- [sequence/bench.md](sequence/bench.md): 공간 하나 벤치 실행 (시퀀스)
- [sequence/level-build.md](sequence/level-build.md): 공간 레벨 조립 (시퀀스)
- [sequence/opening-spec.md](sequence/opening-spec.md): 문·창 BP 만들기와 명세 전달 (시퀀스)
- [sequence/opening-runtime.md](sequence/opening-runtime.md): 문 열기 — 인터페이스로 (시퀀스)
- [sequence/opening-bench.md](sequence/opening-bench.md): 문·창 여닫이 테스트 시퀀스 (시퀀스)

### class/

- [class/lb_plan.md](class/lb_plan.md): lb_plan 모델 (클래스)
- [class/lb_bench.md](class/lb_bench.md): lb_bench 벤치 (클래스)
- [class/levelbuilder.md](class/levelbuilder.md): LevelBuilder 플러그인 (클래스)
- [class/levelbuilder-runtime.md](class/levelbuilder-runtime.md): LevelBuilderRuntime 상세 (클래스)
- [class/levelbuilder-editor.md](class/levelbuilder-editor.md): LevelBuilderEditor 상세 (클래스)
- [class/levelbuilder-tests.md](class/levelbuilder-tests.md): TestTools 와 계약 검사 (클래스)
