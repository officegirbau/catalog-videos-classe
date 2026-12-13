# Catàleg de vídeos didàctics

App local (sense cost) per classificar, resumir i organitzar els vídeos d'Instagram que t'envies
al teu propi xat de WhatsApp. Pensada per a la preparació de classes i tallers de tecnologia
amb gent gran.

## Com funciona

1. Al mòbil: xat amb tu mateix → *Exportar xat* → **Sense multimèdia** → obtens un fitxer `.txt`.
2. Obres l'app i puges aquest fitxer.
3. L'app n'extreu tots els links d'Instagram (sense duplicats) i, amb la IA de Mistral, per cada
   vídeo nou en fa la classificació per curs, un resum i una fitxa didàctica.
4. Al catàleg consultes tot: filtres per curs, cercador, marca "utilitzat a classe" i botó de
   baixada del vídeo (via Snapinsta).

Cursos: Ciberseguretat · IA · WhatsApp · Tecnologia sense por · Altres · Cal revisar.

## Requisits

- **Python 3.9 o superior** ([descarregar Python](https://www.python.org/downloads/)).
  A macOS ja hi és, normalment. A Windows, instal·la'l marcant l'opció *"Add Python to PATH"*.
- Una **clau d'API gratuïta** d'un dels proveïdors d'IA que accepta l'app (sense targeta):
  - **Google Gemini** (recomanat): [aistudio.google.com/apikey](https://aistudio.google.com/apikey) → *Create API key*.
  - **Groq**: [console.groq.com/keys](https://console.groq.com/keys) → *Create API key*.
  - Mistral només amb pla de pagament (el pla gratuït de Mistral no inclou ús de l'API).

## Posar-la en marxa

1. Descarrega aquest repositori: botó verd **Code → Download ZIP**, i descomprimeix-lo
   (o, si fas servir git: `git clone https://github.com/officegirbau/catalog-videos-classe.git`).
2. Obre un terminal a la carpeta descarregada i executa:

   ```
   python app.py
   ```

3. S'obre el navegador a `http://localhost:8000` (si no, obre'l tu).
4. Primera vegada: a la pestanya **Configuració**, tria el proveïdor (Gemini), enganxa la teva
   clau d'API i desa. La clau es guarda només al teu ordinador, a `data/config.json`
   (mai es puja a GitHub).

## Estructura

```
app.py            Servidor local i tota la lògica (només llibreries estàndard de Python)
static/           Interfície (HTML/CSS/JS)
data/             Dades locals: base de dades SQLite i configuració (no es pugen a GitHub)
```

## Notes

- L'app s'executa només al teu ordinador (`localhost`): res no és visible des d'internet.
- Instagram no permet baixar vídeos automàticament; el botó **Baixar vídeo** obre Snapinsta
  amb el link copiat al porta-retalls, per fer-ho amb dos clics.
- Els vídeos sense títol ni descripció pública queden com **Cal revisar**: els pots classificar
  i anotar a mà.
