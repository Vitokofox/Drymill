import requests
from bs4 import BeautifulSoup
import re
import json

def analyze_page():
    base_url = "http://192.168.22.10"
    login_url = f"{base_url}/users/sign_in"
    target_url = f"{base_url}/display/index"
    
    print(f"Iniciando análisis de {target_url}...")
    
    session = requests.Session()
    
    # 1. Login
    print("Obteniendo token de autenticidad...")
    try:
        r = session.get(login_url)
        soup = BeautifulSoup(r.text, 'html.parser')
        token = soup.find('input', dict(name='authenticity_token'))['value']
        
        payload = {
            'utf8': '✓',
            'authenticity_token': token,
            'user[user]': 'supervisor',
            'user[password]': 'nuevaaldea2017',
            'commit': 'Iniciar sesión'
        }
        
        r = session.post(login_url, data=payload)
        if "sign_out" in r.text or r.status_code == 200:
            print("Login exitoso.")
        else:
            print("Fallo el login. Continuando para ver si es público...")
        
        # 2. Get Target Page
        r = session.get(target_url)
        html = r.text
        with open("display_index_source.html", "w", encoding='utf-8') as f:
            f.write(html)
        print(f"Página fuente guardada en display_index_source.html ({len(html)} bytes)")
        
        # 3. Analyze HTML for scripts
        soup = BeautifulSoup(html, 'html.parser')
        scripts = soup.find_all('script')
        print(f"Encontrados {len(scripts)} scripts. Analizando llamadas a datos...")
        
        data_calls = []
        # Keywords to search for
        keywords = ['.json', '/stomp', '/websocket', 'ajax', 'fetch', 'subscribe', 'destination', '/topic/', '/queue/']
        
        # Analyze external scripts
        for s in scripts:
            src = s.get('src')
            if src:
                print(f"  External script: {src}")
                if not src.startswith('http'):
                    src = base_url + src
                # Optionally fetch and analyze big scripts? No, too slow.
            
            # Analyze inline scripts
            content = s.string if s.string else ""
            for k in keywords:
                if k in content.lower():
                    # Extract context
                    matches = re.findall(r'["\']([^"\']*{}[^"\']*)["\']'.format(re.escape(k)), content)
                    for m in matches:
                        data_calls.append(m)
        
        print("\nPosibles puntos de rescate de datos identificados:")
        unique_calls = sorted(list(set(data_calls)))
        for c in unique_calls:
            print(f"  - {c}")
            
        # Analysis summary
        print("\nRESUMEN DE ARQUITECTURA DETECTADA:")
        if "/stomp" in html or "Stomp.client" in html:
            print("  - Usa STOMP (Probablemente RabbitMQ/ActiveMQ) para eventos en tiempo real.")
        if ".json" in html:
            print("  - Usa endpoints JSON para cargar datos iniciales o pollar estados.")

    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    analyze_page()
