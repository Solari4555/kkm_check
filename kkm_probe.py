#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import time
import uuid
import requests
from typing import Optional, Dict, Any

def guid() -> str:
    return str(uuid.uuid4())

def build_base_url(host: str, port: int) -> str:
    host = host.strip().rstrip('/')
    return f"http://{host}:{port}"

def execute_command(base_url: str, payload: Dict[str, Any], timeout: float = 5.0) -> Dict[str, Any]:
    """
    Вызов /Execute с JSON-пayload.
    Возвращает JSON KKMSERVER'а (результат первоначального запроса).
    """
    url = f"{base_url}/Execute"
    resp = requests.post(url, json=payload, timeout=timeout)
    resp.raise_for_status()
    return resp.json()

def get_rezult(base_url: str, id_command: str, timeout: float = 5.0) -> Dict[str, Any]:
    """
    Команда GetRezult по ранее выданному IdCommand.
    """
    payload = {"Command": "GetRezult", "IdCommand": id_command}
    return execute_command(base_url, payload, timeout=timeout)

def wait_result(base_url: str, id_command: str, poll_interval: float = 1.0, max_wait: float = 120.0) -> Dict[str, Any]:
    """
    Ожидание завершения команды (статусы 0/2/3 финальные).
    Status:
      0 = Ok,
      1 = Run,
      2 = Error,
      3 = NotFound,
      4 = NotRun (ожидание готовности)
    """
    waited = 0.0
    last = {}
    while waited <= max_wait:
        last = get_rezult(base_url, id_command)
        status = int(last.get("Status", 4))
        if status in (0, 2, 3):
            return last
        time.sleep(poll_interval)
        waited += poll_interval
    # таймаут ожидания
    return {"Status": 4, "Error": f"Timeout waiting result for IdCommand={id_command}", **last}

def list_devices(base_url: str, timeout: float = 5.0) -> Dict[str, Any]:
    payload = {
        "Command": "List",
        "NumDevice": 0,
        "InnKkm": "",
        "Active": True,
        "OnOff": True,
        "OFD_Error": False,
        "OFD_DateErrorDoc": "2100-01-01T00:00:00",
        "FN_DateEnd": "2100-01-01T00:00:00",
        "FN_MemOverflowl": False,
        "FN_IsFiscal": True,
        "IdCommand": guid(),
        "Timeout": 5
    }
    return execute_command(base_url, payload, timeout=timeout)

def pay_by_payment_card(base_url: str, amount: float, num_device: int = 0, inn_kkm: str = "",
                        poll_interval: float = 1.0, max_wait: float = 120.0) -> Dict[str, Any]:
    """
    PayByPaymentCard — асинхронно (Timeout=1), далее опрос GetRezult.
    """
    idc = guid()
    payload = {
        "Command": "PayByPaymentCard",
        "InnKkm": inn_kkm,
        "NumDevice": num_device,
        "Amount": round(amount, 2),
        "IdCommand": idc,
        "Timeout": 1
    }
    first = execute_command(base_url, payload)
    status = int(first.get("Status", 4))
    if status in (1, 4):
        return wait_result(base_url, idc, poll_interval=poll_interval, max_wait=max_wait)
    else:
        return first

def print_probe_document(base_url: str, text: str, num_device: int = 0,
                         poll_interval: float = 1.0, max_wait: float = 60.0) -> Dict[str, Any]:
    """
    Простой тест печати: одна-две строки текста.
    """
    idc = guid()
    payload = {
        "Command": "PrintDocument",
        "NumDevice": num_device,
        "IdCommand": idc,
        "Timeout": 1,
        "CheckStrings": [
            {"PrintText": {"Text": "KKM Probe", "Font": 2, "Intensity": 10}},
            {"PrintText": {"Text": text, "Font": 3, "Intensity": 5}},
        ],
    }
    first = execute_command(base_url, payload)
    status = int(first.get("Status", 4))
    if status in (1, 4):
        return wait_result(base_url, idc, poll_interval=poll_interval, max_wait=max_wait)
    else:
        return first

def pretty_status(res: Dict[str, Any]) -> str:
    st = res.get("Status")
    mapping = {0: "Ok", 1: "Run", 2: "Error", 3: "NotFound", 4: "NotRun/Timeout"}
    return mapping.get(int(st) if st is not None else 4, f"Unknown({st})")

def main():
    parser = argparse.ArgumentParser(description="KKMSERVER probe tool (card + print).")
    parser.add_argument("--host", default="127.0.0.1", help="KKMSERVER host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5893, help="KKMSERVER port (default: 5893)")
    parser.add_argument("--device", type=int, default=0, help="NumDevice (default: 0)")
    parser.add_argument("--inn", default="", help="InnKkm (default: '')")
    parser.add_argument("--amount", type=float, default=1.00, help="Payment amount for card test (default: 1.00)")
    parser.add_argument("--mode", choices=["card", "print", "both"], default="both",
                        help="What to test: card | print | both (default: both)")
    parser.add_argument("--poll-interval", type=float, default=1.0, help="Poll interval seconds (default: 1.0)")
    parser.add_argument("--wait", type=float, default=120.0, help="Max wait seconds for result (default: 120)")
    args = parser.parse_args()

    base_url = build_base_url(args.host, args.port)
    print(f"[KKM PROBE] Base URL: {base_url}")
    print(f"[KKM PROBE] NumDevice={args.device}, InnKkm='{args.inn}'")

    # Попробуем получить список устройств 
    try:
        devices = list_devices(base_url)
        print(f"[List] Status={pretty_status(devices)} Error='{devices.get('Error','')}'")
        if "ListUnit" in devices:
            print(f"  Found devices: {len(devices['ListUnit'])}")
            for u in devices["ListUnit"]:
                print(f"   - NumDevice={u.get('NumDevice')} Active={u.get('Active')} OnOff={u.get('OnOf')} INN='{u.get('INN')}' Type='{u.get('TypeDevice')}'")
    except Exception as e:
        print(f"[List] Failed: {e}")

    card_ok = None
    print_ok = None

    if args.mode in ("card", "both"):
        print("\n[TEST] PayByPaymentCard…")
        try:
            cres = pay_by_payment_card(
                base_url,
                amount=args.amount,
                num_device=args.device,
                inn_kkm=args.inn,
                poll_interval=args.poll_interval,
                max_wait=args.wait,
            )
            print(f"  Status={pretty_status(cres)} Error='{cres.get('Error','')}'")
            if cres.get("Status") == 0:
                card_ok = True
                # Универсальный ID пригодится для возврата/отмены:
                print(f"  UniversalID: {cres.get('UniversalID','')}")
                print(f"  Slip:\n{cres.get('Slip','')}")
                # Напечатаем чек «работающий вариант»:
                try:
                    pres = print_probe_document(base_url, "CARD OK", num_device=args.device,
                                                poll_interval=args.poll_interval, max_wait=60)
                    print(f"  [Print after card] Status={pretty_status(pres)} Error='{pres.get('Error','')}'")
                except Exception as e:
                    print(f"  [Print after card] Failed: {e}")
            else:
                card_ok = False
        except Exception as e:
            card_ok = False
            print(f"  Card test failed: {e}")

    if args.mode in ("print", "both"):
        print("\n[TEST] PrintDocument…")
        try:
            pres = print_probe_document(base_url, "PRINT OK", num_device=args.device,
                                        poll_interval=args.poll_interval, max_wait=60)
            print(f"  Status={pretty_status(pres)} Error='{pres.get('Error','')}'")
            print_ok = pres.get("Status") == 0
        except Exception as e:
            print_ok = False
            print(f"  Print test failed: {e}")

    print("\n=== SUMMARY ===")
    if card_ok is not None:
        print(f"Card: {'OK' if card_ok else 'FAIL'}")
    if print_ok is not None:
        print(f"Print: {'OK' if print_ok else 'FAIL'}")

    # Дополнительно: если хотя бы что-то удалось — финальный чек
    try:
        txt = "BOTH OK" if (card_ok and print_ok) else (
              "CARD ONLY OK" if card_ok else (
              "PRINT ONLY OK" if print_ok else "BOTH FAIL"))
        pres = print_probe_document(base_url, f"KKM PROBE: {txt}", num_device=args.device,
                                    poll_interval=args.poll_interval, max_wait=60)
        print(f"[Final print] Status={pretty_status(pres)} Error='{pres.get('Error','')}'")
    except Exception as e:
        print(f"[Final print] Failed: {e}")

if __name__ == "__main__":
    main()
