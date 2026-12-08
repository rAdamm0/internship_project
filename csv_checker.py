import pandas as pd
import numpy as np
import argparse
from pathlib import Path
from scipy.stats import circstd
import json


def extract_amplitude(row):
    values = np.asarray(row['data_parsed'], dtype=float)

    if len(values) != 128:
        raise ValueError("Expected 128 CSI bytes")
    amplitude = np.hypot(
        values[0::2], 
        values[1::2]  
    )
    indices = list(range(1, 27)) + list(range(38, 64))

    if int(row["first_word"]) == 1:
        indices.remove(1)
    return amplitude[indices]
  
def extract_phase(row):
    values = np.asarray(row["data_parsed"], dtype=float)

    if len(values) != 128:
        raise ValueError("Expected 128 CSI bytes")
    amplitude = np.arctan2(
        values[0::2], 
        values[1::2]   
    )
    indices = list(range(1, 27)) + list(range(38, 64))

    if int(row["first_word"]) == 1:
        indices.remove(1)

    return amplitude[indices]
  
def packet_Ampdeviation(row):
  values = json.loads(row['amplitude'])
  return np.nanstd(np.asarray(values, dtype = float))

def packet_Phasedeviation(row):
  values = np.asarray(json.loads(row['phase']), dtype=float)
  return circstd(values, high=np.pi, low=-np.pi, nan_policy='omit')

def temporal(df):
  # Removing indexes that werent trasmitted through sig_mode 1, to not count possible anomalies
  newDf = df[df['sig_mode'] == 1].copy()
  results = []
  counter = 0
  for window_id, group in newDf.groupby("window_id"):
    amplitudes = np.stack([
        np.asarray(json.loads(v), dtype=float)
        for v in group["amplitude"]
    ])

    if len(amplitudes) < 2:
        continue

    temporal_std = np.std(amplitudes, axis=0)
    temporal_mean = np.mean(amplitudes, axis=0)

    temporal_cv = np.divide(
        temporal_std,
        temporal_mean,
        out=np.full_like(temporal_std, np.nan),
        where=np.abs(temporal_mean) > 1e-8
    ) * 100
    
    phases = np.stack([
    np.asarray(json.loads(v), dtype=float)
    for v in group["phase"]
    ])

    temporal_phase_std = circstd(
        phases,
        high=np.pi,
        low=-np.pi,
        axis=0,
        nan_policy="omit"
    )

    results.append({
    "window_id": int(window_id),
    "packet_count": len(group),

    "amplitude_mean_per_subcarrier": json.dumps(
        temporal_mean.tolist()
    ),

    "amplitude_std_per_subcarrier": json.dumps(
        temporal_std.tolist()
    ),

    "temporal_amp_cv": json.dumps(
        temporal_cv.tolist()
    ),
    
    "phase_std_per_subcarrier":
        array_to_json(temporal_phase_std),

    "mean_temporal_amp_std": np.mean(temporal_std),
    "median_temporal_amp_cv": np.nanmedian(temporal_cv),

    "mean_rssi": group["rssi"].mean(),
    "mean_snr": group["snr_est_db"].mean(),

    "rssi_std": group["rssi"].std(ddof=0),
    "snr_std": group["snr_est_db"].std(ddof=0)
})
  return pd.DataFrame(results)

def array_to_json(arr):
    return json.dumps([
        None if np.isnan(v) else float(v)
        for v in arr
    ])
    
def df_to_intNumpy(df, col):
  return np.stack(df[col].apply(
    lambda x: int(x)
  ).to_numpy())

def main():
  p = argparse.ArgumentParser()
  p.add_argument('--file', required=True ,help="Path to the csi csv file")
  args = p.parse_args()
  df = pd.read_csv(args.file)
  df['data_parsed'] = df['data'].str.strip("[]").str.split(",").apply(lambda x: [int(v) for v in x])
  # PACKET_COLUMNS
  df['amplitude'] = df.apply(extract_amplitude, axis= 1).apply(array_to_json)
  df['phase'] = df.apply(extract_phase, axis = 1).apply(array_to_json)
  df['mean_amplitude'] = df['amplitude'].apply(
    lambda x: np.nanmean(np.asarray(json.loads(x), dtype=float))
  )
  df['frequency_amp_std'] = df.apply(packet_Ampdeviation, axis=1)
  df['frequency_phase_circstd'] = df.apply(packet_Phasedeviation, axis=1)
  
  # TEMPORAL COLUMNS
  df["window_id"] = np.floor(
    df["esp_elapsed_s"]
  ).astype("int64")
  temporal_df = temporal(df)
  temporal_df["window_id"] = temporal_df['window_id'].astype("int64")
  df = df.merge(
    temporal_df,
    on="window_id",
    how="left",
    validate="many_to_one"
  )
  
  PACKET_COLUMNS = [
      'id',
      'rssi',
      'snr_est_db',
      'amplitude',
      'phase',
      'mean_amplitude',
      'frequency_amp_std',
      'frequency_phase_circstd'
  ]

  TEMPORAL_COLUMNS = [
      'window_id',
      'packet_count',
      'mean_rssi',
      'mean_snr',
      'rssi_std',
      'snr_std',
      'amplitude_mean_per_subcarrier',
      'amplitude_std_per_subcarrier',
      "phase_std_per_subcarrier",
      'temporal_amp_cv',
      'mean_temporal_amp_std',
      'median_temporal_amp_cv'
  ]
    
  path = Path(args.file)
  csv_path = path.with_name(path.stem + "_analysis.csv")

  columns = PACKET_COLUMNS + TEMPORAL_COLUMNS

  df[columns].to_csv(csv_path, index=False)
  
if __name__=='__main__':
  main()