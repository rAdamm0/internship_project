import pandas as pd
import numpy as np
import argparse
from pathlib import Path
from scipy.stats import circstd
import json


def extract_amplitude(row):
    # Convert the parsed CSI buffer into a NumPy array.
    values = np.asarray(row['data_parsed'], dtype=float)

    # Ensure that the CSI buffer contains exactly 128 bytes.
    if len(values) != 128:
        raise ValueError("Expected 128 CSI bytes")

    # Calculate the amplitude of each complex CSI coefficient.
    # ESP32 CSI stores the imaginary component first,
    # followed by the real component.
    # Amplitude = sqrt(I^2 + Q^2).
    amplitude = np.hypot(
        values[0::2],
        values[1::2]
    )

    # Select the 52 relevant LLTF subcarrier indices,
    # excluding the DC and unused subcarriers.
    indices = list(range(1, 27)) + list(range(38, 64))

    # If first_word is set, the first four bytes are invalid.
    # Index 0 is already excluded.
    # Mark coefficient 1 as NaN to preserve subcarrier alignment.
    if int(row["first_word"]) == 1:
        amplitude[1] = np.nan

    return amplitude[indices]


def extract_phase(row):
    # Convert the parsed CSI buffer into a NumPy array.
    values = np.asarray(row["data_parsed"], dtype=float)

    # Ensure that the CSI buffer contains exactly 128 bytes.
    if len(values) != 128:
        raise ValueError("Expected 128 CSI bytes")

    # Calculate the phase of each complex CSI coefficient.
    # Phase = atan2(Q, I), expressed in radians within [-pi, pi].
    phase = np.arctan2(
        values[0::2],
        values[1::2]
    )

    # Select the relevant LLTF subcarrier indices.
    indices = list(range(1, 27)) + list(range(38, 64))

    # Exclude the remaining invalid coefficient when the
    # firmware reports that the first four bytes are invalid.
    if int(row["first_word"]) == 1:
        phase[1] = np.nan

    return phase[indices]


def packet_Ampdeviation(row):
    # Deserialize the amplitude array stored as a JSON string.
    values = json.loads(row['amplitude'])

    # Calculate the population standard deviation across
    # the subcarriers of an individual CSI record.
    # Missing values (NaN) are ignored.
    return np.nanstd(np.asarray(values, dtype=float))


def packet_Phasedeviation(row):
    # Deserialize the phase array into a NumPy array.
    values = np.asarray(json.loads(row['phase']), dtype=float)

    # Calculate the circular standard deviation across the
    # subcarriers of an individual CSI record.
    # Circular statistics account for the periodic nature
    # of phase and the equivalence of -pi and pi.
    return circstd(
        values,
        high=np.pi,
        low=-np.pi,
        nan_policy='omit'
    )


def temporal(df):
    # Retain only HT (IEEE 802.11n) records for temporal analysis.
    newDf = df[df['sig_mode'] == 1].copy()

    # Store the statistics calculated for each temporal window.
    results = []

    # Currently unused counter.
    counter = 0

   # Group records by temporal segment and one-second window.
    # Prevent records belonging to different timestamp sequences
    # from being included in the same temporal statistics.
    for (segment_id, window_id), group in newDf.groupby(
        ["segment_id", "window_id"]
    ):

        # Construct a two-dimensional amplitude matrix:
        # rows represent CSI records;
        # columns represent subcarriers.
        # All amplitude arrays must have the same length.
        amplitudes = np.stack([
            np.asarray(json.loads(v), dtype=float)
            for v in group["amplitude"]
        ])

        # Skip windows containing fewer than two CSI records.
        if len(amplitudes) < 2:
            continue

        # Count the number of valid observations per subcarrier.
        valid_amp_count = np.sum(
            np.isfinite(amplitudes),
            axis=0
        )

        # A mean requires at least one valid observation,
        # while temporal dispersion requires at least two.
        valid_mean = valid_amp_count >= 1
        valid_std = valid_amp_count >= 2

        # Initialize the output arrays with NaN.
        temporal_mean = np.full(amplitudes.shape[1], np.nan)
        temporal_std = np.full(amplitudes.shape[1], np.nan)

        # Calculate statistics only for eligible subcarriers.
        temporal_mean[valid_mean] = np.nanmean(
            amplitudes[:, valid_mean],
            axis=0
        )

        temporal_std[valid_std] = np.nanstd(
            amplitudes[:, valid_std],
            axis=0
        )

        # Calculate the temporal coefficient of variation (CV)
        # independently for each subcarrier:
        #
        # CV = (standard deviation / mean) * 100
        #
        # Avoid division by zero or values close to zero.
        # Undefined coefficients are represented as NaN.
        temporal_cv = np.divide(
            temporal_std,
            temporal_mean,
            out=np.full_like(temporal_std, np.nan),
            where=np.abs(temporal_mean) > 1e-8
        ) * 100

        # Construct a two-dimensional phase matrix:
        # rows represent CSI records;
        # columns represent subcarriers.
        phases = np.stack([
            np.asarray(json.loads(v), dtype=float)
            for v in group["phase"]
        ])

        # Count valid phase observations per subcarrier.
        valid_phase_count = np.sum(
            np.isfinite(phases),
            axis=0
        )

        # Require at least two valid observations to characterize
        # temporal phase dispersion.
        valid_phase = valid_phase_count >= 2

        # Preserve the original subcarrier alignment.
        temporal_phase_std = np.full(
            phases.shape[1],
            np.nan
        )

        # Calculate circular standard deviation only for
        # subcarriers containing sufficient valid observations.
        temporal_phase_std[valid_phase] = circstd(
            phases[:, valid_phase],
            high=np.pi,
            low=-np.pi,
            axis=0,
            nan_policy="omit"
        )

        # Store the statistics associated with the current
        # temporal window.
        results.append({
            
            # Identifier of the temporal segment.
            "segment_id": int(segment_id),
            
            # Identifier of the one-second temporal window.
            "window_id": int(window_id),

            # Number of HT CSI records within the window.
            "packet_count": len(group),

            # Temporal mean amplitude of each subcarrier.
            "amplitude_mean_per_subcarrier": array_to_json(
                temporal_mean
            ),

            # Temporal amplitude standard deviation
            # of each subcarrier.
            "amplitude_std_per_subcarrier": array_to_json(
                temporal_std
            ),

            # Temporal amplitude coefficient of variation
            # of each subcarrier, expressed as a percentage.
            "temporal_amp_cv": array_to_json(
                temporal_cv
            ),

            # Temporal circular standard deviation of the
            # phase of each subcarrier, expressed in radians.
            "phase_std_per_subcarrier":
                array_to_json(temporal_phase_std),

            # Average of the temporal amplitude standard
            # deviations across all selected subcarriers.
            "mean_temporal_amp_std": np.nanmean(temporal_std),

            # Median temporal amplitude coefficient of
            # variation across subcarriers, ignoring NaN values.
            "median_temporal_amp_cv": np.nanmedian(temporal_cv),

            # Mean RSSI and estimated SNR of the HT records
            # belonging to the current temporal window.
            "mean_rssi": group["rssi"].mean(),
            "mean_snr": group["snr_est_db"].mean(),

            # Population standard deviations of RSSI and SNR
            # within the temporal window.
            # ddof=0 uses N as the denominator.
            "rssi_std": group["rssi"].std(ddof=0),
            "snr_std": group["snr_est_db"].std(ddof=0)
        })

    # Convert the collected window-level statistics into
    # a DataFrame containing one row per processed window.
    return pd.DataFrame(results, columns=[
        "segment_id",
        "window_id",
        "packet_count",
        "amplitude_mean_per_subcarrier",
        "amplitude_std_per_subcarrier",
        "temporal_amp_cv",
        "phase_std_per_subcarrier",
        "mean_temporal_amp_std",
        "median_temporal_amp_cv",
        "mean_rssi",
        "mean_snr",
        "rssi_std",
        "snr_std"
    ])


def array_to_json(arr):
    # Serialize a NumPy array into a JSON-compatible string.
    # Convert NumPy numerical values into native Python floats
    # and replace NaN values with JSON null.
    return json.dumps([
        float(v) if np.isfinite(v) else None
        for v in arr
    ])


def df_to_intNumpy(df, col):
    # Convert the values of the specified DataFrame column
    # into integers and combine them into a NumPy array.
    # This function is not currently called by the program.
    return np.stack(df[col].apply(
        lambda x: int(x)
    ).to_numpy())


def main():

    # Define and parse the command-line arguments.
    p = argparse.ArgumentParser()

    p.add_argument(
        '--file',
        required=True,
        help="Path to the csi csv file"
    )

    args = p.parse_args()

    # Load the CSI dataset from the specified CSV file.
    df = pd.read_csv(args.file)

    # Convert the textual representation of the CSI buffer
    # into a Python list of integer values.
    df['data_parsed'] = (
        df['data']
        .str.strip("[]")
        .str.split(",")
        .apply(lambda x: [int(v) for v in x])
    )

    # -----------------------------------------------------
    # PACKET-LEVEL FEATURES
    # -----------------------------------------------------

    # Extract and serialize the amplitude and phase of the
    # selected subcarriers for each individual CSI record.
    df['amplitude'] = (
        df.apply(extract_amplitude, axis=1)
        .apply(array_to_json)
    )

    df['phase'] = (
        df.apply(extract_phase, axis=1)
        .apply(array_to_json)
    )

    # Calculate the mean amplitude across the selected
    # subcarriers of each CSI record.
    df['mean_amplitude'] = df['amplitude'].apply(
        lambda x: np.nanmean(
            np.asarray(json.loads(x), dtype=float)
        )
    )

    # Calculate the amplitude dispersion across subcarriers
    # within each individual CSI record.
    df['frequency_amp_std'] = df.apply(
        packet_Ampdeviation,
        axis=1
    )

    # Calculate the circular phase dispersion across
    # subcarriers within each individual CSI record.
    df['frequency_phase_circstd'] = df.apply(
        packet_Phasedeviation,
        axis=1
    )

    # -----------------------------------------------------
    # TEMPORAL FEATURES
    # -----------------------------------------------------

    # Identify temporal discontinuities caused by suspected
    # ESP32 timestamp resets.
    df["segment_id"] = (
        df["esp_elapsed_s"].diff().lt(0).cumsum()
    ).astype("int64")

    # Assign each record to a one-second window within its
    # corresponding temporal segment.
    df["window_id"] = np.floor(
        df["esp_elapsed_s"]
    ).astype("int64")

    # Calculate temporal statistics for each eligible window
    # using only HT CSI records.
    temporal_df = temporal(df)

    temporal_df["segment_id"] = (
        temporal_df["segment_id"].astype("int64")
    )
    
    # Ensure that the window identifiers in both DataFrames
    # have a compatible integer data type.
    temporal_df["window_id"] = (
        temporal_df['window_id'].astype("int64")
    )

    # Associate every original CSI record with the temporal
    # statistics of its corresponding segment and window.
    #
    # A left join preserves the original CSI records even
    # when their windows have no calculated statistics.
    #
    # many_to_one ensures that each window identifier maps
    # to at most one row in the temporal statistics DataFrame.
    df = df.merge(
        temporal_df,
        on=["segment_id", "window_id"],
        how="left",
        validate="many_to_one"
    )

    # -----------------------------------------------------
    # OUTPUT COLUMN DEFINITIONS
    # -----------------------------------------------------

    # Features associated with individual CSI records.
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

    # Features associated with one-second temporal windows.
    # These values are repeated for every original CSI record
    # belonging to the corresponding window.
    TEMPORAL_COLUMNS = [
        'segment_id',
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

    # -----------------------------------------------------
    # OUTPUT FILE GENERATION
    # -----------------------------------------------------

    # Construct the output path in the same directory as
    # the original CSV file, adding the "_analysis" suffix.
    path = Path(args.file)
    csv_path = path.with_name(path.stem + "_analysis.csv")

    # Combine packet-level and temporal feature columns.
    columns = PACKET_COLUMNS + TEMPORAL_COLUMNS

    # Export the selected features to a CSV file without
    # including the Pandas DataFrame index.
    df[columns].to_csv(csv_path, index=False)


# Execute the analysis only when the script is run directly.
if __name__ == '__main__':
    main()