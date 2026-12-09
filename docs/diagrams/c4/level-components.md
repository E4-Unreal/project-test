# 공간 레벨 구성 (C4 컴포넌트)

```mermaid
---
title: 공간 레벨 구성 (C4 컴포넌트)
---
flowchart TB
  main["<b>L_Id</b><br/>[Component: 메인 맵]"]
  li["<b>LI_Id_Space</b><br/>[Component: Level Instance]<br/>공간 전체 배치"]
  env["<b>Environment</b><br/>[Component: 폴더]<br/>해·하늘·후처리"]
  gp["<b>Gameplay</b><br/>[Component: 폴더]<br/>PlayerStart"]
  st["<b>Structure</b><br/>[Component: 폴더]<br/>건물 PLA·천장"]
  pla["<b>BPP_Id_Building</b><br/>[Component: Packed Level Actor]<br/>고정 건물 ISM"]
  src["<b>LI_Id_Building</b><br/>[Component: PLA 원본 레벨]<br/>고정 메시만"]
  room["<b>방 폴더</b><br/>[Component: 폴더]<br/>문·창·조명"]
  unit["<b>BP_Id_Door·Window</b><br/>[Component: Blueprint]<br/>부모·컴포넌트 설정"]
  leaf["<b>문짝·창짝</b><br/>[Component: StaticMesh]<br/>원점=경첩"]
  glass["<b>유리</b><br/>[Component: 붙은 메시]<br/>Nanite 아님"]
  loose["<b>조명·천장</b><br/>[Component: 액터]<br/>토글 그룹 태그"]
  main -->|배치| li
  main -->|포함| env
  main -->|포함| gp
  li -->|포함| st
  li -->|방마다| room
  st -->|배치| pla
  src -->|묶어 생성| pla
  room -->|배치| unit
  room -->|포함| loose
  unit -->|포함| leaf
  leaf -->|attach| glass
```
