# 공간 레벨 구성 (C4 컴포넌트)

```mermaid
---
title: 공간 레벨 구성 (C4 컴포넌트)
---
flowchart TB
  main["<b>L_Id</b><br/>[Component: 메인 맵]"]
  li["<b>LI_Id_Building</b><br/>[Component: Level Instance]<br/>건물 1채"]
  env["<b>Environment</b><br/>[Component: 폴더]<br/>해·하늘·후처리"]
  gp["<b>Gameplay</b><br/>[Component: 폴더]<br/>PlayerStart"]
  st["<b>Structure</b><br/>[Component: 폴더]<br/>바닥·벽·천장·기둥"]
  room["<b>방 폴더</b><br/>[Component: 폴더]<br/>scene.yaml 이름<br/>문·창·조명"]
  leaf["<b>문짝·창짝</b><br/>[Component: Movable]<br/>Nanite 본체"]
  glass["<b>유리</b><br/>[Component: 붙은 액터]<br/>Nanite 아님"]
  main -->|배치| li
  main -->|포함| env
  main -->|포함| gp
  li -->|포함| st
  li -->|방마다| room
  room -->|포함| leaf
  leaf -->|attach| glass
```
