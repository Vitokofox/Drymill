import subprocess
import os
import sys

try:
    # Use tasklist to find python processes
    cmd = 'tasklist /v /fo csv'
    output = subprocess.check_output(cmd, shell=True).decode('utf-8', errors='ignore')
    
    lines = output.split('\n')
    killed = False
    for line in lines:
        if 'python' in line.lower() and 'watch_plc_speed_lug' in line:
            # Parse CSV line
            parts = line.split(',')
            if len(parts) > 1:
                pid = parts[1].strip('"')
                print(f"Found running PLC monitor process: PID {pid}. Terminating...")
                os.system(f"taskkill /F /PID {pid}")
                killed = True
                
    if not killed:
        print("No background PLC monitor processes found via tasklist window title.")
        print("Searching via wmic query...")
        # Fallback to wmic get processid,commandline
        wmic_cmd = 'wmic process where "name=\'python.exe\'" get processid,commandline /format:csv'
        wmic_out = subprocess.check_output(wmic_cmd, shell=True).decode('utf-8', errors='ignore')
        wmic_lines = wmic_out.split('\n')
        for wl in wmic_lines:
            if 'watch_plc_speed_lug' in wl:
                wparts = [p.strip() for p in wl.split(',') if p.strip()]
                # Last part or second to last is process id
                for wp in wparts:
                    if wp.isdigit():
                        print(f"Found process via wmic: PID {wp}. Terminating...")
                        os.system(f"taskkill /F /PID {wp}")
                        killed = True
                        break
        if not killed:
            print("No processes found.")
except Exception as e:
    print(f"Error: {e}")
