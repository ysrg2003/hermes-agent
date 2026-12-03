#!/usr/bin/env python3
"""
فلتر رسائل भेजها للمستخدم - يضمن أن أي رسالة عربية صادرة لا تحتوي على
حروف غير عربية أو لاتينية، باستثناء:
- روابط HTTP/HTTPS (تُحفظ كما هي)
- أكواد programming بين علامتي ``backticks`` أو كتل ```code```
- مصطلحات تقنية وعلامات تجارية معروفة من القائمة البيضاء

الاستخدام:
    echo "نص الرسالة" | python3 config/message_filter.py
    python3 config/message_filter.py file.txt
"""

import re
import sys

# الحروف العربية (النطاق الأساسي +拡dings)
ARABIC_RE = re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]')
# علامات الترقيم العربية الشائعة
ARABIC_PUNCT = set('،؛؟٪٫٬–—…«»""()[]{}')
# علامات ترقيم مشتركة (إنجليزية/عربية)
COMMON_PUNCT = set('.,!?;:()[]{}''""-—… _')
# الأرقام
DIGITS = set('0123456789')

# القائمة البيضاء للمصطلحات التقنية والعلامات التجارية (بالأحرف الصغيرة للمقارنة)
WHITELIST = {
    'centum', 'pagespeed', 'seo', 'adsense', 'blogger', 'github', 'notebooklm',
    'json', 'html', 'css', 'javascript', 'api', 'url', 'http', 'https', 'rss',
    'xml', 'git', 'npm', 'node', 'react', 'vue', 'angular', 'tailwind', 'bootstrap',
    'wordpress', 'blogspot', 'analytics', 'sitemap', 'robots', 'sdk', 'ui', 'ux',
    'vps', 'dns', 'ip', 'ssh', 'ftp', 'ssl', 'tls', 'cdn', 'cms', 'php', 'sql',
    'mysql', 'postgres', 'linux', 'ubuntu', 'debian', 'windows', 'macos', 'ios',
    'android', 'wifi', 'bluetooth', 'gps', 'usb', 'hdmi', 'vga', 'dvi', 'cpu',
    'gpu', 'ram', 'ssd', 'hdd', 'gb', 'mb', 'kb', 'mbps', 'gbps', 'mhz', 'ghz',
    'pixel', 'dpi', 'rgb', 'hex', 'png', 'jpg', 'jpeg', 'gif', 'svg', 'webp',
    'mp4', 'mp3', 'wav', 'zip', 'tar', 'gz', 'pdf', 'doc', 'docx', 'xls', 'xlsx',
    'ppt', 'pptx', 'txt', 'csv', 'yaml', 'toml', 'ini', 'conf', 'log', 'sh',
    'bash', 'zsh', 'py', 'js', 'ts', 'jsx', 'tsx', 'scss', 'less', 'svg', 'ico',
    'eot', 'woff', 'woff2', 'ttf', 'otf', 'ai', 'psd', 'xd', 'figma', 'sketch',
    'notion', 'slack', 'discord', 'telegram', 'whatsapp', 'twitter', 'facebook',
    'instagram', 'linkedin', 'youtube', 'vimeo', 'dailymotion', 'twitch',
    'spotify', 'soundcloud', 'apple', 'google', 'microsoft', 'amazon', 'meta',
    'ibm', 'oracle', 'adobe', 'salesforce', 'shopify', 'stripe', 'paypal',
    'venmo', 'cashapp', 'revolut', 'wise', 'binance', 'coinbase', 'kraken',
    'bitfinex', 'poloniex', 'bittrex', 'hitbtc', 'kucoin', 'huobi', 'okx',
    'gate', 'bybit', 'deribit', 'ftx', 'crypto', 'bitcoin', 'ethereum',
    'litecoin', 'ripple', 'dogecoin', 'cardano', 'polkadot', 'solana',
    'avalanche', 'terra', 'luna', 'usdt', 'usdc', 'dai', 'busd', 'trx', 'xlm',
    'xmr', 'zec', 'dash', 'eos', 'iota', 'neo', 'qtum', 'ltc', 'xrp',
    'frontend', 'backend', 'fullstack', 'devops', 'ci', 'cd', 'deploy',
    'docker', 'kubernetes', 'k8s', 'aws', 'gcp', 'azure', 'cloudflare',
    'vercel', 'netlify', 'heroku', 'firebase', 'supabase', 'mongodb',
    'redis', 'elasticsearch', 'rabbitmq', 'kafka', 'nginx', 'apache',
    'caddy', 'traefik', 'istio', 'linkerd', 'consul', 'vault', 'terraform',
    'ansible', 'puppet', 'chef', 'vagrant', 'packer', 'consul', 'nomad',
    'prometheus', 'grafana', 'jaeger', 'zipkin', 'elk', 'splunk',
    'datadog', 'newrelic', 'sentry', 'rollbar', 'bugsnag', 'logr',
    'logstash', 'fluentd', 'fluentbit', 'vector', 'telegraf', 'statsd',
    'influxdb', 'timescaledb', 'clickhouse', 'druid', 'presto', 'trino',
    'spark', 'hadoop', 'hive', 'pig', 'sqoop', 'flume', 'storm', 'samza',
    'flink', 'beam', 'airflow', 'luigi', 'dagster', 'prefect', 'dbt',
    'ml', 'ai', 'dl', 'nlp', 'cv', 'rl', 'gan', 'cnn', 'rnn', 'lstm',
    'gru', 'bert', 'gpt', 't5', 'llama', 'claude', 'gemini', 'cohere',
    'mistral', 'mixtral', 'dolly', 'alpaca', 'vicuna', 'oasst', 'fastchat',
    'openassistant', 'stable-diffusion', 'midjourney', 'dalle', 'imagen',
    'whisper', 'tts', 'stt', 'asr', 'ocr', 'nlg', 'nlu', 'rlhf',
    'ppo', 'dqn', 'a3c', 'a2c', 'sac', 'td3', 'ddpg', 'trpo', 'ppo',
    'transformer', 'attention', 'bert', 'roberta', 'xlnet', 'electra',
    'deberta', 'longformer', 'bigbird', 'reformer', 'performer', 'linformer',
    'spanbert', 'mbert', 'xlm', 'xlm-roberta', 'distilbert',
    'albert', 'mobilebert', 'smallbert', 'tinybert',
    'gpt-2', 'gpt-3', 'gpt-3.5', 'gpt-4', 'chatgpt', 'dall-e', 'dall-e-2',
    'dall-e-3', 'midjourney', 'stable-diffusion', 'stable-diffusion-xl',
    'sdxl', 'controlnet', 'embedding', 'vector', 'embeddings', 'pinecone',
    'weaviate', 'milvus', 'qdrant', 'chroma', 'faiss', 'annoy', 'nmslib',
    'huggingface', 'transformers', 'diffusers', 'spacy', 'nltk', 'gensim',
    'fasttext', 'flair', 'stanza', 'stanfordnlp', 'corenlp', 'pattern',
    'textblob', 'polyglot', 'langdetect', 'cld3', 'cld2', 'icu',
    'unidecode', 'chardet', 'ftfy', 'regex', 're2', 'oniguruma', 'pcre',
    'boost', 'cpp', 'c++', 'rust', 'go', 'golang', 'swift', 'kotlin',
    'scala', 'clojure', 'erlang', 'elixir', 'haskell', 'ocaml', 'f#',
    'fsharp', 'lisp', 'scheme', 'racket', 'prolog', 'mercury', 'idris',
    'agda', 'coq', 'lean', 'isabelle', 'hol', 'hol4', 'hol-light',
    'nuprl', 'metamath', 'agda', 'idris2', 'franca', 'idl', 'protobuf',
    'thrift', 'avro', 'json-schema', 'openapi', 'swagger', 'raml',
    'apiblueprint', 'graphql', 'rest', 'soap', 'xmlrpc', 'jsonrpc',
    'grpc', 'websocket', 'sse', 'longpolling', 'comet', 'ajax', 'fetch',
    'axios', 'superagent', 'request', 'got', 'node-fetch', 'cross-fetch',
    'unfetch', 'whatwg-fetch', 'swr', 'react-query', 'vue-query',
    'angular-http', 'ngrx', 'redux', 'mobx', 'recoil', 'zustand',
    'valtio', 'jotai', 'effector', 'xstate', 'robot', 'machina',
    'state-machine', 'statechart', 'scxml', 'uml', 'bpmn', 'dmn',
    'cmmn', 'case', 'bpm', 'dcm', 'dcm4che', 'dcmjs',
    'dicom', 'nifti', 'mgh', 'mgz', 'analyze', 'nrrd', 'mnc', 'mnc2',
    'vtk', 'itk', 'sitk', 'simpleitk', 'dipy', 'nibabel',
    'nilearn', 'pydicom', 'highdicom', 'dicom-web',
    'wadouri', 'wadors', 'dicomweb', 'qido', 'wado', 'stow',
    'restful', 'dicomweb', 'dicom-json', 'dicom-xml', 'dicom-binary',
    'dicom-encapsulated', 'dicom-native', 'dicom-explicit', 'dicom-implicit',
    'dicom-little-endian', 'dicom-big-endian', 'dicom-retired',
    'dicom-standard', 'dicom-private', 'dicom-standard-private',
    'dicom-transfer-syntax', 'dicom-sop-class', 'dicom-sop-instance',
    'dicom-study', 'dicom-series', 'dicom-instance', 'dicom-frame',
    'dicom-pixel-data', 'dicom-overlay', 'dicom-curve', 'dicom-lut',
    'dicom-voilut', 'dicom-modality-lut', 'dicom-voi-lut', 'dicom-presentation',
    'dicom-presentation-state', 'dicom-presentation-state-storage',
    'dicom-key-object-selection', 'dicom-structured-report', 'dicom-sr',
    'dicom-enhanced-sr', 'dicom-comprehensive-sr', 'dicom-basic-text-sr',
    'dockerfile', 'makefile', 'cmake', 'gradle', 'maven', 'pip', 'conda',
    'uv', 'poetry', 'npm', 'yarn', 'pnpm', 'bun', 'deno', 'nextjs', 'nuxt',
    'remix', 'svelte', 'sveltekit', 'astro', 'gatsby', 'docusaurus',
    'jekyll', 'hugo', 'hexo', 'middleman', 'nanoc', 'brunch', 'webpack',
    'vite', 'rollup', 'parcel', 'esbuild', 'snowpack', 'gulp', 'grunt',
    'broccoli', 'browserify', 'requirejs', 'systemjs', 'jspm', 'systemjs',
    'systemjs', 'systemjs', 'systemjs', 'systemjs',
}

# أنماط الحماية (تُستثنى من التصفية وتُعاد لاحقاً)
URL_RE = re.compile(r'https?://[^\s<>"\']+', re.IGNORECASE)
INLINE_CODE_RE = re.compile(r'`[^`]+`')
CODE_BLOCK_RE = re.compile(r'```[\s\S]*?```', re.MULTILINE)


def protect(text):
    """استبدل الأكواد والروابط بمواقع محجوزة لحمايتها من التصفية"""
    placeholders = []

    def repl(m):
        placeholders.append(m.group(0))
        return f"__PLACEHOLDER_{len(placeholders) - 1}__"

    text = CODE_BLOCK_RE.sub(repl, text)
    text = INLINE_CODE_RE.sub(repl, text)
    text = URL_RE.sub(repl, text)
    return text, placeholders


def restore(text, placeholders):
    """إعادة الأكواد والروابط المحمية"""
    for i, ph in enumerate(placeholders):
        text = text.replace(f"__PLACEHOLDER_{i}__", ph)
    return text


def filter_text(text):
    text, placeholders = protect(text)
    result = []
    i = 0
    while i < len(text):
        ch = text[i]
        # الحروف العربية، علامات الترقيم العربية والعامة، الأرقام، المسافات
        if (ARABIC_RE.match(ch) or ch in ARABIC_PUNCT
                or ch in COMMON_PUNCT or ch in DIGITS or ch.isspace()):
            result.append(ch)
            i += 1
        elif ch.isascii() and ch.isalpha():
            # استخراج كلمة لاتينية كاملة (تحتوي على أحرف وشرطات سفلية فقط)
            j = i
            while j < len(text) and (
                    (text[j].isascii() and text[j].isalpha())
                    or text[j] in '-_'):
                j += 1
            word = text[i:j]
            if word.lower() in WHITELIST:
                result.append(word)
            # else: تُحذف الكلمة غير المصرح بها
            i = j
        else:
            # أي حرف آخر (صيني، كوري، روسي، رموز خاصة، إلخ) يُحذف
            i += 1

    text = ''.join(result)
    text = restore(text, placeholders)
    return text


def main():
    if len(sys.argv) > 1:
        with open(sys.argv[1], 'r', encoding='utf-8') as f:
            text = f.read()
    else:
        text = sys.stdin.read()
    sys.stdout.write(filter_text(text))


if __name__ == '__main__':
    main()
