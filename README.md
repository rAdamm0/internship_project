# Overview

This project presents an experimental protocol for collecting Wi-Fi Channel State Information (CSI) using the firmware provided by [esp-csi](https://github.com/espressif/esp-csi).

CSI describes the characteristics of the wireless communication channel and is represented as an array of complex-valued coefficients, associated with individual OFDM subcarriers.

These coefficients are used to derive amplitude and phase information, which can be analysed to investigate variations in the wireless channel caused by changes in the receiver's position, velocity, and movement, as well as changes in the surrounding environment.

# Repository Structure

The repository consists of four main files:

- `collect_csi.py`: Python script responsible for collecting CSI data
  from an ESP32 running the esp-csi firmware and storing it in CSV format.
- `csv_checker.py`: Python script responsible for processing and analysing
  the collected CSI data. It can be executed independently or automatically
  invoked by `collect_csi.py` when the `--analysis` flag is specified.
- `configuration.json`: JSON configuration file defining the experimental
  setup, environmental information, and acquisition parameters.
- `requirements.txt`: List of Python dependencies required to run the scripts.

# Usage

## 1. Prerequisites

Before collecting CSI data, ensure that:

- Python is installed on the host machine.
- The ESP32 has been flashed with the appropriate
  [esp-csi](https://github.com/espressif/esp-csi) firmware.
- The ESP32 is connected to the host machine through a USB serial interface.
- A Wi-Fi access point is available and properly configured.

## 2. Environment Setup

Create a Python virtual environment:

```bash
python -m venv venv
```

Activate the virtual environment:

**Linux/macOS**

```bash
source venv/bin/activate
```

**Windows (PowerShell)**

```powershell
.\venv\Scripts\Activate.ps1
```

Install the required dependencies:

```bash
pip install -r requirements.txt
```

## 3. Configuration

Before starting an experimental campaign, update the
`configuration.json` file with the information regarding
the experimental environment, hardware, and Wi-Fi configuration.

This information provides context for the collected dataset and
helps ensure the reproducibility of the experiments.

## 4. Data Collection

To display all available command-line arguments, run:

```bash
python collect_csi.py --help
```

Example of a CSI acquisition:

```bash
python collect_csi.py --port /dev/ttyUSB0 \
    --session S001 \
    --position P01 \
    --trial 1 \
    --x 2.27 --y 5.36 --z 0.74 \
    --orientation 0 \
    --people 1 \
    --timer 5 \ # minutes
    --antenna \
    --snr-from-noise \
    --yes
```

The script collects CSI data through the serial interface,
validates the received data, and stores it in a CSV file
alongside the associated experimental metadata.

> [!IMPORTANT]
> During data collection, ensure that no other applications or processes,
> such as the Arduino IDE Serial Monitor or the ESP-IDF Monitor, are
> accessing the serial port, as this may interfere with data acquisition.

> [!NOTE]
> At the beginning of the acquisition, the script requests the user
> to confirm that they have reviewed the contents of `configuration.json`.
>
> At the end of the acquisition, the user is prompted to provide a
> description of any changes that occurred in the experimental environment.
> This last prompt is skipped if the flag `--yes` is specified.

## 5. Data Analysis

The collected CSI data can be processed independently using:

```bash
python csv_checker.py --file <path_to_csv>
```

Alternatively, the analysis can be performed automatically
after the acquisition has been completed by specifying the
`--analysis` flag when executing `collect_csi.py`.

# Output Files

## 1. Data Collection

The collected data is stored in a CSV file following the naming
convention `{Session ID}-{Trial ID}-{Position ID}`.

The combination of these identifiers uniquely identifies an acquisition,
provided that the same identifiers are not reused within the dataset.

The generated files are organised according to the following directory
structure, using Session ID `S001`, Trial ID `T001`, and Position ID
`P01` as an example:

```text
dataset/
└── S001/
    └── T001/
        ├── S001-T001-P01.bin
        ├── S001-T001-P01.log
        ├── S001-T001-P01.json
        └── S001-T001-P01.csv
```

Each generated file serves a different purpose:

- **`.bin`**: Contains the raw bytes read from the serial interface
  during acquisition, primarily for debugging purposes.
- **`.log`**: Contains acquisition statistics and information about
  received lines that failed the validation checks.
- **`.json`**: Contains the experimental configuration available in
  `configuration.json` at the time of acquisition.
- **`.csv`**: Contains the collected CSI data, packet metadata,
  device-side timestamps, host-side timestamps, and additional
  experimental metadata provided by the user, such as receiver
  coordinates, orientation, and antenna configuration.

## 2. Data Analysis

Executing the analysis script independently or enabling the
`--analysis` flag during data collection generates an additional
CSV file following the original naming convention, with the
`_analysis` suffix:

```text
S001-T001-P01_analysis.csv
```

This file contains the amplitude and phase values derived from
the raw CSI coefficients, as well as statistical features, including
means and standard deviations, computed across subcarriers and
within temporal windows.

Further details regarding the extracted features and their
calculation are available in the technical report.

# Documentation

A detailed technical report is available in the
[docs](./docs/) directory.

The report provides a comprehensive description of the experimental
setup, acquisition protocol, script implementation, dataset structure,
data validation mechanisms, and CSI feature extraction methodology.

Readers interested in the technical and methodological aspects of
this project are encouraged to consult the report.

The technical report is written in Italian.

*Author: Adam Paolo Razzino*
*Academic Year: 2026/2027*