#!/usr/bin/env python3
"""
Requires: 
    pip install pyserial
"""
import argparse
import csv
import json
import time
from datetime import datetime, timezone
from pathlib import Path
import serial
import subprocess
import sys

# Creation of the csv file fields
STANDARD = 'type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,secondary_channel,local_timestamp,ant,sig_len,rx_format,len,first_word,data'.split(',')
EXTRA = ['x_m','y_m','z_m','receiver_orientation_deg','host_utc','host_elapsed_s','host_monotonic_ns','esp_elapsed_s','snr_est_db','noise_validated','people_present', 'external_antenna_connected']

def main():
    # Define the command-line interface and acquisition metadata.
    p = argparse.ArgumentParser()
    p.add_argument('--yes', '-y', action='store_true', help='Automatically start the next trial without confirmation')
    p.add_argument('--analysis', action='store_true', help="Automatically perform analyzation over the data collected")
    p.add_argument('--timer', type=int, default= 5, help='Timer in minutes for how long a singular measurement will be')
    p.add_argument('--people', type=int, default=0, help='Number of people present in the room at the start of the measurement')
    p.add_argument('--port', required=True, help='Serial port connected to the esp32')
    p.add_argument('--baud', type=int, default=921600, help='Baud rate of the communicatin with the esp32')
    p.add_argument('--session', required=True, help='Session identifier, must be unique')
    p.add_argument('--trial', type=int, required=True, help='Trial identifier, must be unique for the session')
    p.add_argument('--position', required=True, help='Position identifier')
    p.add_argument('--x', type=float, required=True, help='X coordinate regarding the Position')
    p.add_argument('--y', type=float, required=True, help='Y coordinate regarding the Position')
    p.add_argument('--z', type=float, default=0, help='Z coordinate regarding the Position, default = 0')
    p.add_argument('--orientation', type=float, required=True, help='Orientation of the esp32 based on the X axis')
    p.add_argument('--snr-from-noise', action='store_true', help='Allows the program to calculate the snr value from the noise floor and RSSI')
    p.add_argument('--antenna', action='store_true', help='Indicates that an external antenna is connected')

    args = p.parse_args()




    # Initialize the trial counter from the requested starting number.
    trial_number = args.trial
    # Requesting to confirm the viewing of the file configuration.json
    val = input("Was the configuration.json checked? (y/n):\n")
    if(val!= "y"):
        print("Check the correctness of the content of configuration.json")
        return
    configuration = Path("configuration.json")
    # Check that the configuration path exists before opening the serial connection.
    if not configuration.exists():
        print("Configuration file not found")
        return
    

    # Open serial connection only once
    with serial.Serial(args.port, args.baud, timeout=1) as ser:
        # Waits for the UART driver to sync with the correct baud 
        # Discard initial serial traffic during the warm-up interval.
        warmup_start = time.monotonic()

        while time.monotonic() - warmup_start < 2:
            ser.read(ser.in_waiting or 1)
        # Consume an additional line to try to align with a line boundary.
        ser.readline()

        
        # Repeat acquisitions using the same open serial connection.
        while True:
            interrupted = False
            # Preparation of file paths and names
            trial = f"T{trial_number:03d}"
            filename = f"{args.session}_{trial}_{args.position}.csv"
            output_dir = Path("dataset") / args.session / trial
            output_dir.mkdir(parents=True, exist_ok=True)
            output = output_dir / filename
            log = output.with_suffix(".log")
            config = output.with_suffix(".json")
            raw_output = output.with_suffix(".bin")
            # Reject non-positive acquisition durations.
            if args.timer <= 0:
                p.error("--timer must be positive")
            if output.exists():
                p.error(f"Output already exists: {output}")
            # Copying the configuration file with the unique name in the correct folder
            with configuration.open('r', encoding='utf-8') as c,\
                config.open('w+', encoding='utf-8') as c1:
                 for line in c:
                      c1.write(line)

            print(f"\nStarting trial {trial}")

            # Track the first valid ESP timestamp of the current uninterrupted sequence.
            first_esp_us = None
            # Keep the previous unsigned timestamp for wrap/reset detection.
            prev_esp_us = None
            # Accumulate full 32-bit timestamp cycles, in microseconds.
            wrap_offset = 0
            # Track the previous unsigned record identifier.
            prev_raw_id = None
            # Track the previous extended identifier to count gaps.
            prev_extended_id = None
            # Accumulate full 32-bit identifier cycles.
            id_wrap_offset = 0
            read_id = 0

            # Initialize per-trial acquisition and diagnostic counters.
            stats = {
                'received_lines' : 0,
                'received_csi_lines':{
                    'number' : 0,
                    'percentage' : 0.0
                    },
                'written': {
                    'number' : 0,
                    'total_percentage' : 0.0,
                    'csi_percentage' : 0.0
                    },
                'malformed': {
                    'number' : 0,
                    'total_percentage' : 0.0,
                    'csi_percentage' : 0.0
                    },
                'other_lines': {
                    'number' : 0,
                    'percentage' : 0.0
                    },
                'id_resets' : 0,
                'id_gaps' : 0,
                'id_out_of_order' : 0,
                'empty_reads' : 0,
                'unterminated_reads' : 0,
                'decode_errors' : 0
            }

            # Discard queued input from before this trial.
            ser.reset_input_buffer()
            # Consume one more line before collecting records.
            ser.readline()
            # Opens for writing the csv, log and bin files
            with output.open('x', newline='', encoding='utf-8') as f, \
                 log.open('a+', encoding='utf-8') as l, \
                 raw_output.open('wb') as raw_file:
                writer = csv.DictWriter(f, fieldnames=STANDARD + EXTRA)
                writer.writeheader()
                try:
                    # Starts timer
                    # Set the shared monotonic time origin in nanoseconds for the acquisition timer and host elapsed time.
                    initial_time = time.monotonic_ns()
                    # Convert the requested acquisition duration from minutes to nanoseconds.
                    duration = args.timer * 60 * 1_000_000_000
                    # Cycles until the time elapsed is equal to the timer
                    # Continue reading until the requested duration has elapsed.
                    while time.monotonic_ns() - initial_time < duration:
                        # Read until LF or the serial timeout; the result may be partial.
                        raw = ser.readline()
                        # Count every read attempt, including empty reads.
                        read_id += 1
                        # Saves directly to the bin file the raw line read
                        raw_file.write(raw)
                        
                        # Count timeouts yielding no bytes separately from nonempty reads.
                        if not raw:
                            stats['empty_reads'] += 1
                            continue
                        
                        stats['received_lines'] +=1
                        
                        
                        
                        # Capture host timestamps after the serial read (not at radio reception).
                        now_ns = time.monotonic_ns()
                        now_utc = datetime.now(timezone.utc).isoformat(
                            timespec='microseconds'
                        )
                        timestamp = now_utc
                        
                        # Check line termination for diagnostics; partial lines are still parsed.
                        terminated = raw.endswith(b"\n")
                        if not terminated:
                            stats['unterminated_reads'] += 1

                        try:
                            # Attempt strict UTF-8 decoding before falling back to replacement characters.
                            line = raw.decode('utf-8', errors='strict')
                        except UnicodeDecodeError:
                            stats['decode_errors'] += 1
                            line = raw.decode("utf-8", errors="replace")
                        
                        # Remove serial line-ending characters without stripping other content.
                        line = line.rstrip("\r\n")
                        
                        # Log incomplete or non-CSI reads for diagnostics.
                        if not terminated or not line.startswith("CSI_DATA,"):
                            l.write(
                                f"READ={read_id}, "
                                f"time_ns={time.monotonic_ns()}, "
                                f"length={len(raw)}, "
                                f"terminated={raw.endswith(b'\n')}, "
                                f"raw={raw!r}\n"
                            )
                            l.write(
                                f"SERIAL_DEBUG--{args.session}-{trial}-{args.position}"
                                f"-->{timestamp}: "
                                f"terminated: {terminated}, "
                                f"length={len(raw)}, "
                                f"raw={raw!r}\n"
                            )
                        
                        # Classify non-CSI lines and exclude them from CSV parsing.
                        if not line.startswith('CSI_DATA,'):
                            stats['other_lines']['number'] += 1
                            l.write(
                                f"OTHER_LINES--{args.session}-{trial}-{args.position}"
                                f"-->{timestamp}: {line!r}\n"
                            )
                            continue


                        # Count all CSI-prefixed lines, including those that later fail validation.
                        stats['received_csi_lines']['number'] += 1

                        try:
                            # Parse the CSV record while respecting the quoted CSI array.
                            values = next(csv.reader([line], strict=True))

                            if len(values) != len(STANDARD):
                                raise ValueError('unexpected column count')

                            # Associate each parsed field with its native column name.
                            row = dict(zip(STANDARD, values))

                            length = int(row['len'])
                            # Decode the textual CSI array into a Python list.
                            csi = json.loads(row['data'])

                            # Validate the declared byte count and complete real/imaginary pairs.
                            if (
                                not isinstance(csi, list)
                                or length != len(csi)
                                or length % 2
                            ):
                                raise ValueError('invalid CSI length')

                            # Require every CSI byte to be a signed 8-bit integer, excluding booleans.
                            if not all(
                                isinstance(v, int)
                                and not isinstance(v, bool)
                                and -128 <= v <= 127
                                for v in csi
                            ):
                                raise ValueError('invalid CSI values')

                            # Accept signed or unsigned textual representations of the 32-bit timestamp.
                            esp_raw = int(row['local_timestamp'])

                            if not -(2**31) <= esp_raw < 2**32:
                                raise ValueError("bad esp timestamp")

                            # Recover the original unsigned value despite signed firmware formatting.
                            esp_us = esp_raw & 0xFFFFFFFF

                            rssi = int(row['rssi'])
                            noise = int(row['noise_floor'])
                            
                            # Parse the record identifier inside the malformed-record validation block.
                            id_value = int(row["id"])

                            # Accept signed and unsigned textual representations of a 32-bit identifier.
                            if not -(2**31) <= id_value < 2**32:
                                raise ValueError("bad CSI identifier")

                        # Log malformed CSI records and skip them.
                        except (ValueError, TypeError, csv.Error) as e:
                            stats['malformed']['number'] += 1

                            l.write(
                                f"MALFORMED--{args.session}-{trial}-{args.position}"
                                f"-->{timestamp}: {e}: {line}\n"
                            )

                            continue

                        # Detect a backward timestamp jump using the half-range heuristic.
                        if prev_esp_us is not None and esp_us < prev_esp_us:
                            # Treat a jump exceeding half the counter range as a wrap-around.
                            if prev_esp_us - esp_us > 2**31:
                                # Add one full counter cycle to preserve elapsed-time continuity.
                                wrap_offset += 2**32
                            else:
                                # Treat a smaller backward jump as a suspected reset and rebase time.
                                first_esp_us = None
                                wrap_offset = 0

                        prev_esp_us = esp_us
                        # Construct a timestamp extended beyond the native 32-bit range.
                        extended_us = wrap_offset + esp_us

                        # Use the first valid timestamp after initialization or a suspected reset as origin.
                        if first_esp_us is None:
                            first_esp_us = extended_us

                        # Define the modulus and half-range of the 32-bit identifier.
                        ID_MODULUS = 1 << 32
                        ID_HALF_RANGE = 1 << 31

                        # Recover the unsigned 32-bit identifier before checking sequence continuity.
                        raw_id = id_value & 0xFFFFFFFF

                        # Distinguish suspected identifier wraps from resets using the same heuristic.
                        if prev_raw_id is not None and raw_id < prev_raw_id:
                            if prev_raw_id - raw_id > ID_HALF_RANGE:
                                id_wrap_offset += ID_MODULUS
                            else:
                                # Classify smaller backward ID jumps as suspected resets, not confirmed restarts.
                                stats["id_resets"] += 1
                                id_wrap_offset = 0
                                prev_extended_id = None

                        # Construct the extended record identifier.
                        extended_id = id_wrap_offset + raw_id

                        # Count missing identifiers only within the current uninterrupted sequence.
                        if prev_extended_id is not None:
                            difference = extended_id - prev_extended_id

                            if difference > 1:
                                stats["id_gaps"] += difference - 1
                            # Count non-increasing extended IDs reaching this branch (including duplicates).
                            elif difference <= 0:
                                stats["id_out_of_order"] += 1

                        prev_raw_id = raw_id
                        prev_extended_id = extended_id
                        # Store the extended ID rather than the original printed identifier.
                        row["id"] = extended_id

                        # Estimate SNR only when explicitly enabled and noise is within the chosen range.
                        snr = (
                            rssi - noise
                            if args.snr_from_noise and -120 <= noise <= -20
                            else ''
                        )
                    
                        # Append spatial metadata, host/ESP timing, SNR and experimental conditions.
                        row.update(
                            x_m=args.x,
                            y_m=args.y,
                            z_m=args.z,
                            receiver_orientation_deg=args.orientation,
                            host_utc=now_utc,
                            # Convert the elapsed host time from nanoseconds to seconds.
                            host_elapsed_s=f'{(now_ns-initial_time)/1e9:.6f}',
                            host_monotonic_ns=now_ns,
                            esp_elapsed_s=f'{(extended_us-first_esp_us)/1e6:.6f}',
                            snr_est_db=snr,
                            # The flag is true only when SNR estimation is requested and noise passes the range check.
                            noise_validated=int(
                                args.snr_from_noise and -120 <= noise <= -20
                            ),
                            people_present=args.people,
                            external_antenna_connected = 1 if args.antenna else 0
                        )
                        

                        # Write the validated and enriched record to the CSV file.
                        writer.writerow(row)
                        stats['written']['number'] += 1


                        # Flush the CSV buffer every 100 successfully written records.
                        if stats['written']['number'] % 100 == 0:
                            f.flush()

                # Mark user interruption; the finally block still records statistics.
                except KeyboardInterrupt:
                    print("\nTrial interrupted by user.")
                    interrupted = True
                    break

                # Finalize statistics and prepend the JSON summary to the diagnostic log.
                finally:
                    if(stats['received_lines'] != 0):
                        stats['other_lines']['percentage'] = stats['other_lines']['number']/stats['received_lines']*100
                        stats['received_csi_lines']['percentage'] = stats['received_csi_lines']['number'] / stats['received_lines'] * 100
                        stats['malformed']['total_percentage'] = stats['malformed']['number']/stats['received_lines']*100
                        stats['written']['total_percentage'] = stats['written']['number']/stats['received_lines']*100
                    if(stats['received_csi_lines']['number'] != 0):
                        stats['malformed']['csi_percentage'] = stats['malformed']['number']/stats['received_csi_lines']['number']*100
                        stats['written']['csi_percentage'] = stats['written']['number']/stats['received_csi_lines']['number']*100
                    # Compute the actual acquisition duration in seconds using the common monotonic origin.
                    durationTime = (time.monotonic_ns() - initial_time) / 1e9
                    f.flush()
                    # Return to the beginning of the log to preserve existing diagnostic messages.
                    l.seek(0)
                    stats.setdefault("interrupted", interrupted)
                    stats.setdefault("duration", durationTime)
                    stats.setdefault("environment_changes", "Missing statement caused by --yes flag")
                    if not args.yes:
                        stats["environment_changes"] = input(f"Environment changes during the measurements - {datetime.now(timezone.utc)}\n")
                    print(json.dumps(stats, indent=2))
                    data = f"{json.dumps(stats, indent=2)}\n" + l.read()
                    # Close the original log handle before reopening the file for rewriting.
                    l.close()
                    with log.open('w+', encoding='utf-8') as l:
                                    l.write(f"{data}")
        
            # Optionally invoke the post-processing script with the current Python interpreter.
            if args.analysis:
                print(f"Data collection terminated, starting analysis and saving it in {output.with_name(output.stem + "_analysis.csv")}")
                # Run the analysis in the same Python environment and raise on failure.
                subprocess.run([
                    sys.executable,
                    "./csv_checker.py",
                    "--file",
                    str(output.resolve())
                ], check=True)

                print("Analysis completed.")
            
            if not args.yes: 
                answer = input("\nStart another trial? (y/n): ").strip().lower()
                if answer != 'y':
                    print("Acquisition finished.")
                    break

            # Advance the trial identifier for the next acquisition.
            trial_number += 1


if __name__=='__main__':
    main()