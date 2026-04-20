from flask import Flask, request, jsonify, render_template
import requests
from bs4 import BeautifulSoup
import urllib.parse
import json
import re
import concurrent.futures
import unicodedata

app = Flask(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
}

def normalize_text(text):
    text = text.lower()
    text = unicodedata.normalize('NFKD', text).encode('ASCII', 'ignore').decode('utf-8')
    return text

def is_valid_result(title, query):
    norm_title = normalize_text(title)
    norm_query = normalize_text(query)
    
    # 1. Filtro Anti-Lixo MÁXIMO
    accessories = [
        'capa', 'case', 'pelicula', 'carregador', 'cabo', 'pulseira', 
        'caixa vazia', 'suporte', 'acessorio', 'peca', 'bateria', 'refil', 'filtro', 'pano', 'mop', 'escova', 'motor', 'roda', 'kit'
    ]
    if not any(acc in norm_query for acc in accessories):
        for acc in accessories:
            if re.search(r'\b' + acc + r'\b', norm_title):
                return False

    # 2. Filtro de Relevância Mínima
    query_words = [w for w in norm_query.split() if len(w) > 2]
    if query_words:
        # Conta quantas palavras da pesquisa estão no título do anúncio
        matches = sum(1 for w in query_words if w in norm_title)
        
        # Se o título não tiver ABSOLUTAMENTE NENHUMA palavra da sua pesquisa, é lixo sugerido pela loja.
        if matches == 0:
            return False
            
        # Exige que pelo menos 30% das palavras pesquisadas estejam no título
        # Isso permite anúncios sem o código de série (ex: "Robô Aspirador Inteligente"),
        # mas impede coisas totalmente aleatórias como "Liquidificador"
        if matches / len(query_words) < 0.3:
            return False

    return True

def search_mercadolivre(query):
    encoded_query = urllib.parse.quote(query)
    url = f"https://lista.mercadolivre.com.br/{encoded_query}"
    results = []
    try:
        response = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(response.text, 'html.parser')
        items = soup.select('.ui-search-layout__item')
        
        for item in items[:50]:
            title_tag = item.find('h2') or item.find('a', class_='poly-component__title') or item.find('h3')
            if not title_tag: continue
            
            title = title_tag.text.strip()
            if not is_valid_result(title, query):
                continue
            
            price_tag = item.select_one('.andes-money-amount__fraction')
            if not price_tag: continue
            
            price_clean = price_tag.text.strip().replace('.', '').replace(',', '.')
            try: price = float(price_clean)
            except: price = 0.0
                
            img_tag = item.find('img')
            img_url = img_tag.get('data-src') or img_tag.get('src') if img_tag else ""
            
            link_tag = item.find('a')
            item_url = link_tag.get('href') if link_tag else "#"
            
            results.append({
                "store": "Mercado Livre",
                "title": title,
                "price": price,
                "price_formatted": f"R$ {price_tag.text.strip()}",
                "image": img_url,
                "link": item_url
            })
    except Exception as e:
        print(f"Erro ML: {e}")
    return results

def search_kabum(query):
    encoded_query = urllib.parse.quote(query)
    url = f"https://www.kabum.com.br/busca/{encoded_query}"
    results = []
    try:
        response = requests.get(url, headers=HEADERS, timeout=15)
        soup = BeautifulSoup(response.text, 'html.parser')
        script = soup.find('script', id='__NEXT_DATA__')
        if script:
            data = json.loads(script.text)
            items = data.get('props',{}).get('pageProps',{}).get('data',{}).get('catalogServer',{}).get('data',[])
            for item in items[:50]:
                title = item.get('name', '')
                if not title or not is_valid_result(title, query):
                    continue
                    
                price = item.get('price', 0)
                if not price: continue
                
                img_url = item.get('image', '')
                if not img_url.startswith('http'):
                    img_url = "https://images.kabum.com.br/produtos/fotos/" + img_url
                    
                results.append({
                    "store": "Kabum",
                    "title": title,
                    "price": float(price),
                    "price_formatted": f"R$ {price:.2f}".replace('.',','),
                    "image": img_url,
                    "link": f"https://www.kabum.com.br/produto/{item.get('code')}"
                })
    except Exception as e:
        print(f"Erro Kabum: {e}")
    return results

def search_magalu(query):
    encoded_query = urllib.parse.quote(query)
    url = f"https://www.magazineluiza.com.br/busca/{encoded_query}"
    results = []
    try:
        response = requests.get(url, headers=HEADERS, timeout=15)
        
        titles = re.findall(r'"title":"([^"]+)"', response.text)
        prices = re.findall(r'"price":(\d+\.\d+)', response.text)
        images = re.findall(r'"image":"(https://[^\"]+)"', response.text)
        urls = re.findall(r'"url":"(https://www.magazineluiza.com.br/[^\"]+)"', response.text)
        
        added = set()
        for i in range(min(len(titles), len(prices), len(urls))):
            t = titles[i]
            if t in added or "magazineluiza" not in urls[i]: continue
            added.add(t)
            
            if not is_valid_result(t, query):
                continue
            
            p = float(prices[i])
            img = images[i] if i < len(images) else ""
            
            results.append({
                "store": "Magazine Luiza",
                "title": t,
                "price": p,
                "price_formatted": f"R$ {p:.2f}".replace('.',','),
                "image": img,
                "link": urls[i]
            })
            if len(results) >= 50: break
            
    except Exception as e:
        print(f"Erro Magalu: {e}")
    return results

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/search')
def api_search():
    query = request.args.get('q', '')
    if not query:
        return jsonify([])
        
    all_results = []
    
    with concurrent.futures.ThreadPoolExecutor() as executor:
        f1 = executor.submit(search_mercadolivre, query)
        f2 = executor.submit(search_kabum, query)
        f3 = executor.submit(search_magalu, query)
        
        all_results.extend(f1.result())
        all_results.extend(f2.result())
        all_results.extend(f3.result())
    
    all_results.sort(key=lambda x: x['price'])
    
    return jsonify({
        "items": all_results,
        "query": query
    })

if __name__ == '__main__':
    app.run(debug=True, port=5000, use_reloader=False)
