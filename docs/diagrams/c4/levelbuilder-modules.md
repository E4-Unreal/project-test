# LevelBuilder 플러그인 모듈 (C4 컴포넌트)

```mermaid
---
title: LevelBuilder 플러그인 모듈 (C4 컴포넌트)
---
flowchart TB
  py["<b>levelbuilder/lb.py</b><br/>[Container: Python]<br/>도면→명세→호출"]
  ed["<b>LevelBuilderEditor</b><br/>[Component: Editor 모듈]<br/>빌더·테스트 실행기"]
  rt["<b>LevelBuilderRuntime</b><br/>[Component: Runtime 모듈]<br/>계약·기본 구현"]
  tt["<b>LevelBuilderTestTools</b><br/>[Component: DeveloperTool 모듈]<br/>여닫이 구동 액터"]
  game["<b>게임 모듈</b><br/>[Component: Runtime]<br/>자기 문·창 구현"]
  eng["<b>엔진</b><br/>[Component: UnrealEd·Engine]<br/>PLA 빌더·Kismet"]
  pkg["<b>출시 빌드</b><br/>[Container: 쿠킹 결과]<br/>Runtime 만 포함"]
  py -->|Python 호출| ed
  ed -->|의존| rt
  ed -->|의존| eng
  game -.->|선택: 인터페이스 구현| rt
  rt -->|포함| pkg
  tt -->|의존| rt
  tt -.->|출시 빌드 제외| pkg
```
