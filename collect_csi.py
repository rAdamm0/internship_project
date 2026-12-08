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

STANDARD = 'type,id,mac,rssi,rate,sig_mode,mcs,bandwidth,smoothing,not_sounding,aggregation,stbc,fec_coding,sgi,noise_floor,ampdu_cnt,channel,secondary_channel,local_timestamp,ant,sig_len,rx_format,len,first_word,data'.split(',')
EXTRA = ['x_m','y_m','z_m','receiver_orientation_deg','host_utc','host_elapsed_s','host_monotonic_ns','esp_elapsed_s','snr_est_db','noise_validated','people_present', 'external_antenna_connected']

def main():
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




    trial_number = args.trial
    val = input("Was the configuration.json checked? (y/n):\n")
    if(val!= "y"):
        print("Check the correctness of the content of configuration.json")
        return
    configuration = Path("configuration.json")
    if(not configuration.exists):
        print("Configuration file not found")
        return
    

    # Open serial connection only once
    with serial.Serial(args.port, args.baud, timeout=1) as ser:
        warmup_start = time.monotonic()

        while time.monotonic() - warmup_start < 2:
            ser.read(ser.in_waiting or 1)

        ser.readline()

        while True:
            interrupted = False
            trial = f"T{trial_number:03d}"
            filename = f"{args.session}_{trial}_{args.position}.csv"
            output_dir = Path("dataset") / args.session / trial
            output_dir.mkdir(parents=True, exist_ok=True)
            output = output_dir / filename
            log = output.with_suffix(".log")
            config = output.with_suffix(".json")
            raw_output = output.with_suffix(".bin")

            if output.exists():
                p.error(f"Output already exists: {output}")

            with configuration.open('r', encoding='utf-8') as c,\
                config.open('w+', encoding='utf-8') as c1:
                 for line in c:
                      c1.write(line)

            print(f"\nStarting trial {trial}")

            start_ns = time.monotonic_ns()
            first_esp_us = None
            prev_esp_us = None
            wrap_offset = 0
            prev_raw_id = None
            prev_extended_id = None
            id_wrap_offset = 0
            read_id = 0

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

            ser.reset_input_buffer()
            ser.readline()
            
            with output.open('x', newline='', encoding='utf-8') as f, \
                 log.open('a+', encoding='utf-8') as l, \
                 raw_output.open('wb') as raw_file:
                writer = csv.DictWriter(f, fieldnames=STANDARD + EXTRA)
                writer.writeheader()
                try:
                    initial_time = time.monotonic()

                    while time.monotonic() - initial_time < args.timer * 60:
                        raw = ser.readline()
                        read_id += 1
                        raw_file.write(raw)
                        
                        if not raw:
                            stats.setdefault("empty_reads",0)
                            stats['empty_reads'] += 1
                            continue
                        
                        stats['received_lines'] +=1
                        
                        
                        
                        now_ns = time.monotonic_ns()
                        now_utc = datetime.now(timezone.utc).isoformat(
                            timespec='microseconds'
                        )
                        timestamp = now_utc
                        
                        terminated = raw.endswith(b"\n")
                        if not terminated:
                            stats.setdefault('unterminated_reads',0)
                            stats['unterminated_reads'] += 1

                        try:
                            line = raw.decode('utf-8', errors='strict')
                        except UnicodeDecodeError:
                            stats.setdefault("decode_errors", 0)
                            stats['decode_errors'] += 1
                            line = raw.decode("utf-8", errors="replace")
                        
                        line = line.rstrip("\r\n")
                        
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
                        
                        if not line.startswith('CSI_DATA,'):
                            stats['other_lines']['number'] += 1
                            l.write(
                                f"OTHER_LINES--{args.session}-{trial}-{args.position}"
                                f"-->{timestamp}: {line!r}\n"
                            )
                            continue


                        stats['received_csi_lines']['number'] += 1

                        try:
                            values = next(csv.reader([line], strict=True))

                            if len(values) != len(STANDARD):
                                raise ValueError('unexpected column count')

                            row = dict(zip(STANDARD, values))

                            length = int(row['len'])
                            csi = json.loads(row['data'])

                            if (
                                not isinstance(csi, list)
                                or length != len(csi)
                                or length % 2
                            ):
                                raise ValueError('invalid CSI length')

                            if not all(
                                isinstance(v, int)
                                and not isinstance(v, bool)
                                and -128 <= v <= 127
                                for v in csi
                            ):
                                raise ValueError('invalid CSI values')

                            esp_raw = int(row['local_timestamp'])

                            if not -(2**31) <= esp_raw < 2**32:
                                raise ValueError("bad esp timestamp")

                            esp_us = esp_raw & 0xFFFFFFFF

                            rssi = int(row['rssi'])
                            noise = int(row['noise_floor'])

                        except (ValueError, TypeError, csv.Error) as e:
                            stats['malformed']['number'] += 1

                            l.write(
                                f"MALFORMED--{args.session}-{trial}-{args.position}"
                                f"-->{timestamp}: {line}\n"
                            )

                            continue

                        if prev_esp_us is not None and esp_us < prev_esp_us:
                            if prev_esp_us - esp_us > 2**31:
                                wrap_offset += 2**32
                            else:
                                first_esp_us = None
                                wrap_offset = 0

                        prev_esp_us = esp_us
                        extended_us = wrap_offset + esp_us

                        if first_esp_us is None:
                            first_esp_us = extended_us

                        ID_MODULUS = 1 << 32
                        ID_HALF_RANGE = 1 << 31

                        raw_id = int(row["id"]) & 0xFFFFFFFF

                        if prev_raw_id is not None and raw_id < prev_raw_id:
                            if prev_raw_id - raw_id > ID_HALF_RANGE:
                                id_wrap_offset += ID_MODULUS
                            else:
                                stats["id_resets"] += 1
                                id_wrap_offset = 0
                                prev_extended_id = None

                        extended_id = id_wrap_offset + raw_id

                        if prev_extended_id is not None:
                            difference = extended_id - prev_extended_id

                            if difference > 1:
                                stats["id_gaps"] += difference - 1
                            elif difference <= 0:
                                stats["id_out_of_order"] += 1

                        prev_raw_id = raw_id
                        prev_extended_id = extended_id
                        row["id"] = extended_id

                        snr = (
                            rssi - noise
                            if args.snr_from_noise and -120 <= noise <= -20
                            else ''
                        )
                    
                        row.update(
                            x_m=args.x,
                            y_m=args.y,
                            z_m=args.z,
                            receiver_orientation_deg=args.orientation,
                            host_utc=now_utc,
                            host_elapsed_s=f'{(now_ns-start_ns)/1e9:.6f}',
                            host_monotonic_ns=now_ns,
                            esp_elapsed_s=f'{(extended_us-first_esp_us)/1e6:.6f}',
                            snr_est_db=snr,
                            noise_validated=int(
                                args.snr_from_noise and -120 <= noise <= -20
                            ),
                            people_present=args.people,
                            external_antenna_connected = 1 if args.antenna else 0
                        )
                        

                        writer.writerow(row)
                        stats['written']['number'] += 1


                        if stats['written']['number'] % 100 == 0:
                            f.flush()

                except KeyboardInterrupt:
                    print("\nTrial interrupted by user.")
                    interrupted = True
                    break

                finally:
                    if(stats['received_lines'] != 0):
                        stats['other_lines']['percentage'] = stats['other_lines']['number']/stats['received_lines']*100
                        stats['received_csi_lines']['percentage'] = stats['received_csi_lines']['number'] / stats['received_lines'] * 100
                        stats['malformed']['total_percentage'] = stats['malformed']['number']/stats['received_lines']*100
                        stats['written']['total_percentage'] = stats['written']['number']/stats['received_lines']*100
                    if(stats['received_csi_lines']['number'] != 0):
                        stats['malformed']['csi_percentage'] = stats['malformed']['number']/stats['received_csi_lines']['number']*100
                        stats['written']['csi_percentage'] = stats['written']['number']/stats['received_csi_lines']['number']*100
                    durationTime = time.monotonic() - initial_time
                    f.flush()
                    l.seek(0)
                    stats.setdefault("interrupted", interrupted)
                    stats.setdefault("duration", durationTime)
                    stats.setdefault("environment_changes", "Missing statement caused by --yes flag")
                    if not args.yes:
                        stats["environment_changes"] = input(f"Environment changes during the measurements - {datetime.now(timezone.utc)}\n")
                    print(json.dumps(stats, indent=2))
                    data = f"{json.dumps(stats, indent=2)}\n" + l.read()
                    with log.open('w+', encoding='utf-8') as l:
                                    l.write(f"{data}")
        
            if args.analysis:
                print(f"Data collection terminated, starting analysis and saving it in {output.with_name(output.stem + "_analysis.csv")}")
                p = subprocess.run([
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

            trial_number += 1


if __name__=='__main__':
    main()
