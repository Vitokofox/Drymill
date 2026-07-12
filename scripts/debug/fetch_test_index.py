import requests
from bs4 import BeautifulSoup
import json

def test_endpoints():
    base = "http://192.168.22.10"
    session = requests.Session()
    
    # Simple login
    r = session.get(f"{base}/users/sign_in")
    soup = BeautifulSoup(r.text, 'html.parser')
    token = soup.find('input', dict(name='authenticity_token'))['value']
    session.post(f"{base}/users/sign_in", data={
        'user[user]': 'supervisor', 'user[password]': 'nuevaaldea2017', 
        'authenticity_token': token, 'commit': 'Iniciar sesión'
    })

    # Test endpoints
    endpoints = [
        "/display/index.json",
        "/debug/product.json?pages=1",
        "/display/online_products.json"
    ]
    
    for ep in endpoints:
        try:
            r = session.get(base + ep, timeout=10)
            print(f"Endpoint: {ep} | Status: {r.status_code} | Bytes: {len(r.text)}")
            if r.status_code == 200:
                print(f"  Sample: {r.text[:300]}")
        except:
            print(f"Endpoint: {ep} | FAILED")

if __name__ == "__main__":
    test_endpoints()
