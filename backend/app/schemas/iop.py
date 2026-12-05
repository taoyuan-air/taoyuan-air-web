from datetime import date
from typing import Optional, Union

from pydantic import BaseModel


class IOPSummary(BaseModel):
    iop_id: str
    iop_name: str
    start_date: date
    end_date: date
    description: Optional[str]
    trigger_samples: int   # VOCs 觸發採樣罐數
    uav_samples: int       # 無人機 VOCs 採樣罐數
    aerosol_samples: int   # 氣膠化學濾紙數
    lcs_sites: int = 0     # 微型感測器測站數
    hg_samples: int = 0    # 大氣汞採樣天數
    wind_lidar_days: int = 0  # 此 IOP 期間內有風光達資料的天數
    spatial_days: int = 0     # PM2.5 空間推估圖的天數（data/raw/IOP/spatial-pictures）


class IOPVariable(BaseModel):
    variables_id: int
    variables_name: str
    unit: str

VOCsVariable = IOPVariable


class VOCsSample(BaseModel):
    sample_id: int
    site: str
    sampling_type: str           # 'trigger' / 'uav'
    sample_time: str             # 'YYYY-MM-DD HH:MM'
    batch: Optional[int]
    height_m: Optional[float]
    canister_no: str
    # key = variables_id（字串）；value = 濃度、'N.D.' 等原始標記，或沒有資料時為 None
    values: dict[str, Union[float, str, None]]


class VOCsTable(BaseModel):
    iop_id: str
    variables: list[VOCsVariable]
    samples: list[VOCsSample]


class AerosolSample(BaseModel):
    sample_id: int
    site: str
    pm_size: str                 # 'PM2.5' / 'PM1'
    sample_date: str             # 'YYYY-MM-DD'
    # key = variables_id（字串）；value = 濃度、'NA'/'ND'/'NQ'/'N/A' 標記，或沒有資料時為 None
    values: dict[str, Union[float, str, None]]


class AerosolTable(BaseModel):
    iop_id: str
    variables: list[IOPVariable]
    samples: list[AerosolSample]


class LCSSite(BaseModel):
    site: str
    device_id: Optional[str]
    latitude: Optional[float]
    longitude: Optional[float]


class LCSRow(BaseModel):
    site: str
    obs_time: str                # 'YYYY-MM-DD HH:MM'，台灣時間，代表該小時的開始
    # key = variables_id（字串）；value = 數值、'QC'（QC 剔除），或缺值時為 None
    values: dict[str, Union[float, str, None]]


class LCSTable(BaseModel):
    iop_id: str
    variables: list[IOPVariable]
    sites: list[LCSSite]
    rows: list[LCSRow]


class HgSample(BaseModel):
    sample_id: int
    site: str
    sample_date: str             # 'YYYY-MM-DD'
    start_time: Optional[str]    # 'YYYY-MM-DD HH:MM'，台灣時間
    end_time: Optional[str]
    # key = variables_id（字串）；value = 濃度、'NA'/'ND'/'NQ'/'N/A' 標記，或沒有資料時為 None
    values: dict[str, Union[float, str, None]]


class HgTable(BaseModel):
    iop_id: str
    variables: list[IOPVariable]
    samples: list[HgSample]
