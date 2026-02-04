# DART 기반 미니 온톨로지 (예시) — Mermaid 시각화

아래는 DART의 **「2. 주요 제품 및 서비스」**(주요 제품)와 **「3. 원재료 및 생산설비」**(구체적 용도/주요 매입처)에서 추출 가능한 정보를 기준으로 만든 **미니 온톨로지 + 예시 그래프**입니다.

## 1) 온톨로지(개념/관계) 다이어그램

```mermaid
classDiagram
  class Company
  class Division
  class Product
  class Input
  class UseCase

  Company "1" --> "many" Division : HAS_DIVISION
  Division "1" --> "many" Product : PRODUCES
  Division "1" --> "many" Input : PROCURES
  Input "1" --> "many" UseCase : USED_FOR
  Input "many" --> "many" Company : SUPPLIED_BY
  Input "many" --> "many" Product : MATERIAL_FOR
  Input "many" --> "many" Input : MADE_FROM
```

## 2) 예시(삼성전자) 지식그래프 시각화

```mermaid
graph LR
  SE[Company: 삼성전자]
  SKS[Company: SK실트론]
  SEM[Company: 삼성전기]

  subgraph DIV[Divisions]
    DX[Division: DX]
    DS[Division: DS]
    SDC[Division: SDC]
    HAR[Division: Harman]
  end

  SE -->|HAS_DIVISION| DX
  SE -->|HAS_DIVISION| DS
  SE -->|HAS_DIVISION| SDC
  SE -->|HAS_DIVISION| HAR

  subgraph P[Major Products]
    PDX[TV/모니터/냉장고/세탁기/에어컨/스마트폰/네트워크시스템/PC]
    PDS[DRAM/NAND Flash/모바일AP]
    PSDC[스마트폰용 OLED 패널]
    PHAR[디지털 콕핏/카오디오/포터블 스피커]
  end

  DX -->|PRODUCES| PDX
  DS -->|PRODUCES| PDS
  SDC -->|PRODUCES| PSDC
  HAR -->|PRODUCES| PHAR

  subgraph INP["Key Inputs / UseCase / Suppliers"]
    I1[Input: 모바일AP 솔루션]
    U1[Use: CPU]
    S1[Supplier: Qualcomm]
    S2[Supplier: MediaTek]

    I2[Input: 디스플레이 패널]
    U2[Use: TV·모니터용 화면표시장치]
    S3[Supplier: AUO]
    S4[Supplier: CSOT]

    I3[Input: Camera Module]
    U3[Use: 스마트폰 카메라]
    S6[Supplier: 엠씨넥스]

    I4[Input: Chemical]
    U4[Use: 원판 가공]
    S7[Supplier: 솔브레인]

    I5[Input: Wafer]
    U5[Use: 반도체 원판]
    S8[Supplier: SILTRONIC]

    I6[Input: FPCA]
    U6[Use: 구동회로]
    S10[Supplier: 비에이치]

    I7[Input: Cover Glass]
    U7[Use: 강화유리]
    S11[Supplier: Apple]
    S12[Supplier: LENS]

    I8["Input: SOC (System-On-Chip)"]
    U8[Use: CPU]
    S13[Supplier: NVIDIA]
    S14[Supplier: Intel]

    I9[Input: 통신 모듈]
    U9[Use: 차량 통신]
    S15[Supplier: WNC]
  end

  DX -->|PROCURES| I1 -->|USED_FOR| U1
  I1 -->|SUPPLIED_BY| S1
  I1 -->|SUPPLIED_BY| S2

  DX -->|PROCURES| I2 -->|USED_FOR| U2
  I2 -->|SUPPLIED_BY| S3
  I2 -->|SUPPLIED_BY| S4

  DX -->|PROCURES| I3 -->|USED_FOR| U3
  I3 -->|SUPPLIED_BY| SEM
  I3 -->|SUPPLIED_BY| S6

  DS -->|PROCURES| I4 -->|USED_FOR| U4
  I4 -->|SUPPLIED_BY| S7

  DS -->|PROCURES| I5 -->|USED_FOR| U5
  I5 -->|SUPPLIED_BY| S8
  I5 -->|SUPPLIED_BY| SKS

  SDC -->|PROCURES| I6 -->|USED_FOR| U6
  I6 -->|SUPPLIED_BY| S10

  SDC -->|PROCURES| I7 -->|USED_FOR| U7
  I7 -->|SUPPLIED_BY| S11
  I7 -->|SUPPLIED_BY| S12

  HAR -->|PROCURES| I8 -->|USED_FOR| U8
  I8 -->|SUPPLIED_BY| S13
  I8 -->|SUPPLIED_BY| S14

  HAR -->|PROCURES| I9 -->|USED_FOR| U9
  I9 -->|SUPPLIED_BY| S15

  %% --- SK실트론(공급사) 쪽으로 2-hop 확장: "공급사 -> 생산 제품 -> 원재료" ---
  subgraph SKS_GRAPH[SK실트론: 제품/원재료]
    SKS_P1[Product: Si Wafer]
    SKS_P2[Product: SiC Wafer]
    SKS_P3[Product: Wafer 판매]

    SKS_I1[Input: Polysilicon]
    SKS_I2[Input: Metallurgical Si.]
    SKS_I3[Input: SiC Powder]
  end

  SKS -->|PRODUCES| SKS_P1
  SKS -->|PRODUCES| SKS_P2
  SKS -->|PRODUCES| SKS_P3

  SKS -->|PROCURES| SKS_I1
  SKS -->|PROCURES| SKS_I3

  SKS_I1 -->|MATERIAL_FOR| SKS_P1
  SKS_I3 -->|MATERIAL_FOR| SKS_P2
  SKS_I1 -->|MADE_FROM| SKS_I2

  %% --- 삼성전기(공급사/부품사) 쪽으로 2-hop 확장: "공급사 -> 사업부/제품 -> 원재료/매입처" ---
  %% DART 예시: 주요제품(MLCC/패키지기판/카메라모듈) + 원재료(센서IC 등) + 매입처(삼성전자/SONY 등)
  subgraph SEM_GRAPH[삼성전기: 제품/원재료]
    SEM_DIV1[Division: 컴포넌트]
    SEM_DIV2[Division: 패키지솔루션]
    SEM_DIV3[Division: 광학솔루션]

    SEM_P1["Product: 수동소자(MLCC/Inductor/Chip Resistor)"]
    SEM_U1["Use: 스마트폰용/전장용/PC용"]
    SEM_P2["Product: 반도체패키지기판"]
    SEM_U2["Use: PC용/스마트폰용"]
    SEM_P3["Product: 카메라모듈"]
    SEM_U3["Use: 스마트폰용/전장용"]

    SEM_I1["Input: PASTE/POWDER"]
    SEM_I1U["Use: 콘덴서 주재료"]
    SEM_S1[Supplier: SHOEI]
    SEM_S2[Supplier: GUANGBO]

    SEM_I2["Input: FILM"]
    SEM_I2U["Use: 적층 Base"]
    SEM_S3[Supplier: TORAY]
    SEM_S4[Supplier: COSMO]

    SEM_I3["Input: CCL/PPG"]
    SEM_I3U["Use: 기판축"]
    SEM_S5[Supplier: MITSUBISHI]
    SEM_S6[Supplier: RESONAC]

    SEM_I4["Input: 약품류"]
    SEM_I4U["Use: 도금"]
    SEM_S7[Supplier: ATOTECH]
    SEM_S8["Supplier: NR G&C"]

    SEM_I5["Input: 센서 IC"]
    SEM_I5U["Use: 센서"]
    SEM_S9[Supplier: SONY]

    SEM_I6["Input: ACTUATOR"]
    SEM_I6U["Use: 구동장치"]
    SEM_S10[Supplier: ACTRO]
    SEM_S11["Supplier: HAESUNG OPTICS"]
  end

  SEM -->|HAS_DIVISION| SEM_DIV1
  SEM -->|HAS_DIVISION| SEM_DIV2
  SEM -->|HAS_DIVISION| SEM_DIV3

  SEM_DIV1 -->|PRODUCES| SEM_P1 -->|USED_FOR| SEM_U1
  SEM_DIV2 -->|PRODUCES| SEM_P2 -->|USED_FOR| SEM_U2
  SEM_DIV3 -->|PRODUCES| SEM_P3 -->|USED_FOR| SEM_U3

  SEM_DIV1 -->|PROCURES| SEM_I1 -->|USED_FOR| SEM_I1U
  SEM_I1 -->|SUPPLIED_BY| SEM_S1
  SEM_I1 -->|SUPPLIED_BY| SEM_S2

  SEM_DIV1 -->|PROCURES| SEM_I2 -->|USED_FOR| SEM_I2U
  SEM_I2 -->|SUPPLIED_BY| SEM_S3
  SEM_I2 -->|SUPPLIED_BY| SEM_S4

  SEM_DIV2 -->|PROCURES| SEM_I3 -->|USED_FOR| SEM_I3U
  SEM_I3 -->|SUPPLIED_BY| SEM_S5
  SEM_I3 -->|SUPPLIED_BY| SEM_S6

  SEM_DIV2 -->|PROCURES| SEM_I4 -->|USED_FOR| SEM_I4U
  SEM_I4 -->|SUPPLIED_BY| SEM_S7
  SEM_I4 -->|SUPPLIED_BY| SEM_S8

  SEM_DIV3 -->|PROCURES| SEM_I5 -->|USED_FOR| SEM_I5U
  SEM_I5 -->|SUPPLIED_BY| SE
  SEM_I5 -->|SUPPLIED_BY| SEM_S9

  SEM_DIV3 -->|PROCURES| SEM_I6 -->|USED_FOR| SEM_I6U
  SEM_I6 -->|SUPPLIED_BY| SEM_S10
  SEM_I6 -->|SUPPLIED_BY| SEM_S11

  %% 삼성전자 ↔ 삼성전기 관계를 한 눈에 보이게 명시(공급/조달)
  SEM -->|SUPPLIES_TO| SE
  SE -->|PROCURES_FROM| SEM
```
