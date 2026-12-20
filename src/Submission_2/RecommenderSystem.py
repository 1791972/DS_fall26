"""
RecommenderSystem.py - Sistema de recomendación (Fases 2 y 3)

Fase 2  find_similar_images():
    Índice IVF (Inverted File Index) construido con k-means en preprocess():
      - Los 10.000 vectores de imagen (512 dimensiones, normalizados) se
        agrupan en NUM_CLUSTERS clústeres.
      - Cada clúster guarda la lista de sus miembros (lista invertida).
      - En una consulta solo comparamos con los centroides y con los miembros
        de los clústeres más cercanos (~MIN_CANDIDATOS) en vez de con 10.000.
      - El top-k se saca con un heap (heapq.nlargest) y se guarda en caché.
    Como los vectores están normalizados, similitud coseno = producto escalar.

Fase 3  find_transition_prompts():
    Grafo de similitud sobre un subconjunto de candidatos:
      - Candidatos = vecinos del origen, del destino y del "punto medio".
      - Aristas = los VECINOS_GRAFO más cercanos, con peso = 1 - coseno.
        (1 - cos = ||a-b||^2 / 2: penaliza los saltos largos y favorece
         transiciones graduales con pasos intermedios.)
      - Dijkstra (con heapq) desde el origen hasta el destino.

Solo se usa la librería estándar de Python.
"""

import json
import heapq
import math
import os
import random
import uuid as libreria_uuid
from operator import mul

# Producto escalar: math.sumprod (en C) existe desde Python 3.12
if hasattr(math, 'sumprod'):
    producto_escalar = math.sumprod
else:
    def producto_escalar(a, b):
        return sum(map(mul, a, b))


def nombre_sin_extension(ruta) -> str:
    """'carpeta/abc.png' -> 'abc'"""
    nombre = str(ruta).replace('\\', '/').split('/')[-1]
    if nombre.lower().endswith('.png'):
        nombre = nombre[:-4]
    return nombre


class Gallery:
    """Galería mínima que devuelve find_similar_images (atributo 'images')."""

    def __init__(self, images=None):
        self.images = list(images) if images else []

    def add_image_at_end(self, uuid: str) -> None:
        self.images.append(uuid)

    def remove_first_image(self) -> None:
        if self.images:
            self.images.pop(0)

    def remove_last_image(self) -> None:
        if self.images:
            self.images.pop()

    def __len__(self):
        return len(self.images)


class RecommenderSystem:
    # ---- parámetros Fase 2
    NUM_CLUSTERS = 100        # clústeres del k-means
    TAM_MUESTRA = 3000        # imágenes usadas en las iteraciones del k-means
    ITERACIONES = 6           # iteraciones del k-means
    MIN_CANDIDATOS = 400      # candidatos mínimos a comparar en cada consulta
    MIN_CLUSTERS = 2          # clústeres mínimos a visitar

    # ---- parámetros Fase 3
    VECINOS_EXTREMO = 60      # vecinos del origen, del destino y del punto medio
    VECINOS_GRAFO = 8         # aristas por nodo en el grafo de candidatos

    def __init__(self, vectors_path: str, image_data=None, image_id=None):
        """Carga los vectores CLIP y crea los mapas UUID <-> nombre de archivo."""
        self.vectors_path = vectors_path
        self.image_data = image_data
        self.image_id = image_id

        with open(vectors_path, 'r') as f:
            contenido = json.load(f)
        if isinstance(contenido, dict) and "vectors" in contenido:
            contenido = contenido["vectors"]

        self.nombres = []         # índice -> nombre de archivo (clave del JSON)
        self.vectores = []        # índice -> vector de imagen normalizado
        for clave, entrada in contenido.items():
            vector = entrada.get("image_embedding") if isinstance(entrada, dict) else entrada
            if not vector:
                continue
            norma = math.sqrt(producto_escalar(vector, vector))
            if norma > 0 and abs(norma - 1.0) > 1e-6:
                vector = [x / norma for x in vector]
            self.nombres.append(nombre_sin_extension(clave))
            self.vectores.append(vector)
        del contenido             # liberamos memoria (text_embedding no se usa)

        self.indice_nombre = {}   # nombre de archivo -> índice
        for i in range(len(self.nombres)):
            self.indice_nombre[self.nombres[i]] = i

        self._crear_mapas_ids()

        self.preprocesado = False
        self.cache_similares = {}     # (consulta, k) -> lista de uuids
        self.cache_prompts = {}       # índice -> prompt
        self.con_prompt = None        # índices de imágenes con prompt real

    # ------------------------------------------------------------- identificadores
    def _crear_mapas_ids(self):
        """Crea:  id (uuid o nombre) -> índice   e   índice -> uuid a devolver."""
        n = len(self.nombres)
        self.id_a_indice = dict(self.indice_nombre)   # el nombre de archivo también vale
        self.indice_a_uuid = [None] * n
        self.indice_a_uuid_datos = [None] * n          # uuid que usa image_data

        def enlazar(uuid, ruta):
            i = self.indice_nombre.get(nombre_sin_extension(ruta))
            if i is not None and uuid:
                self.id_a_indice[uuid] = i
                if self.indice_a_uuid[i] is None:
                    self.indice_a_uuid[i] = uuid
            return i

        # 1) UUIDs que ha generado ImageID
        if self.image_id is not None:
            mapa = getattr(self.image_id, '_uuid_to_file', None)
            if isinstance(mapa, dict):
                for uuid, ruta in mapa.items():
                    enlazar(uuid, ruta)

        # 2) UUIDs que hay en ImageData
        if self.image_data is not None:
            datos = getattr(self.image_data, 'data', None)
            if isinstance(datos, dict):
                for uuid, entrada in datos.items():
                    i = enlazar(uuid, entrada['file'])
                    if i is not None:
                        self.indice_a_uuid_datos[i] = uuid

        # 3) UUID "estándar" de la práctica: uuid5(NAMESPACE_URL, 'nombre.png')
        for i in range(n):
            uuid = str(libreria_uuid.uuid5(libreria_uuid.NAMESPACE_URL, self.nombres[i] + '.png'))
            if uuid not in self.id_a_indice:
                self.id_a_indice[uuid] = i
            if self.indice_a_uuid[i] is None:
                self.indice_a_uuid[i] = uuid

    def _buscar_indice(self, identificador):
        """Devuelve el índice interno de un uuid o nombre de archivo (o None)."""
        if identificador is None:
            return None
        identificador = str(identificador)
        if identificador in self.id_a_indice:
            return self.id_a_indice[identificador]
        return self.id_a_indice.get(nombre_sin_extension(identificador))

    # ------------------------------------------------------------- preprocess
    def preprocess(self):
        """Construye el índice IVF (k-means) para la Fase 2."""
        if self.preprocesado:
            return
        vectores = self.vectores
        n = len(vectores)
        if n == 0:
            self.preprocesado = True
            return
        num_clusters = max(1, min(self.NUM_CLUSTERS, n // 20))
        aleatorio = random.Random(12345)
        dimension = len(vectores[0])

        if n <= self.TAM_MUESTRA:
            muestra = vectores
        else:
            muestra = aleatorio.sample(vectores, self.TAM_MUESTRA)
        centroides = [list(v) for v in aleatorio.sample(muestra, num_clusters)]

        def asignar(puntos, centroides):
            """Para cada punto, el índice del centroide más parecido."""
            etiquetas = []
            for v in puntos:
                mejor, mejor_sim = 0, -2.0
                for c in range(len(centroides)):
                    sim = producto_escalar(v, centroides[c])
                    if sim > mejor_sim:
                        mejor_sim, mejor = sim, c
                etiquetas.append(mejor)
            return etiquetas

        def recalcular(puntos, etiquetas):
            """Nuevo centroide = media (normalizada) de sus puntos."""
            sumas = [[0.0] * dimension for _ in range(num_clusters)]
            contador = [0] * num_clusters
            for v, c in zip(puntos, etiquetas):
                suma = sumas[c]
                for j in range(dimension):
                    suma[j] += v[j]
                contador[c] += 1
            nuevos = []
            for c in range(num_clusters):
                if contador[c] == 0:                     # clúster vacío: punto al azar
                    nuevos.append(list(aleatorio.choice(puntos)))
                else:
                    norma = math.sqrt(producto_escalar(sumas[c], sumas[c])) or 1.0
                    nuevos.append([x / norma for x in sumas[c]])
            return nuevos

        for _ in range(self.ITERACIONES):                 # iteraciones con la muestra
            centroides = recalcular(muestra, asignar(muestra, centroides))
        etiquetas = asignar(vectores, centroides)         # asignación final (todos)
        centroides = recalcular(vectores, etiquetas)
        etiquetas = asignar(vectores, centroides)

        listas = [[] for _ in range(num_clusters)]
        for i in range(n):
            listas[etiquetas[i]].append(i)

        self.centroides = []
        self.listas_invertidas = []
        for c in range(num_clusters):
            if listas[c]:
                self.centroides.append(centroides[c])
                self.listas_invertidas.append(listas[c])
        self.preprocesado = True

    @staticmethod
    def cosine_similarity(vec_a, vec_b):
        """Similitud coseno entre dos vectores."""
        dot = producto_escalar(vec_a, vec_b)
        norm_a = math.sqrt(producto_escalar(vec_a, vec_a))
        norm_b = math.sqrt(producto_escalar(vec_b, vec_b))
        return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0

    # ------------------------------------------------------------- Fase 2
    def _vecinos_ivf(self, indice_consulta, k):
        """Top-k (índices) más parecidos usando el IVF. Excluye la propia imagen."""
        consulta = self.vectores[indice_consulta]

        # Ordenamos los clústeres por parecido con la consulta
        sims_centroides = []
        for c in range(len(self.centroides)):
            sims_centroides.append((producto_escalar(consulta, self.centroides[c]), c))
        sims_centroides.sort(reverse=True)

        # Juntamos candidatos de los clústeres más cercanos
        candidatos = []
        visitados = 0
        for _, c in sims_centroides:
            candidatos.extend(self.listas_invertidas[c])
            visitados += 1
            if visitados >= self.MIN_CLUSTERS and len(candidatos) >= self.MIN_CANDIDATOS:
                break

        puntuados = []
        for i in candidatos:
            if i != indice_consulta:
                puntuados.append((producto_escalar(consulta, self.vectores[i]), i))
        mejores = heapq.nlargest(k, puntuados)
        return [i for _, i in mejores]

    def find_similar_images(self, query_uuid: str, k: int = 10) -> Gallery:
        """Retorna una Gallery amb els k UUIDs més similars (de més a menys)."""
        clave = (query_uuid, k)
        if clave in self.cache_similares:
            return Gallery(self.cache_similares[clave])

        indice = self._buscar_indice(query_uuid)
        if indice is None or k <= 0:
            return Gallery([])
        if not self.preprocesado:
            self.preprocess()

        # Si la consulta es un nombre de archivo (clave de clip_vectors, que ya
        # es un UUID), devolvemos nombres de archivo; si es un UUID de ImageID,
        # devolvemos UUIDs de ImageID. Así siempre son comparables.
        consulta_es_nombre = nombre_sin_extension(query_uuid) in self.indice_nombre
        resultado = []
        for i in self._vecinos_ivf(indice, k):
            if consulta_es_nombre or self.indice_a_uuid[i] is None:
                resultado.append(self.nombres[i])
            else:
                resultado.append(self.indice_a_uuid[i])
        self.cache_similares[clave] = resultado
        return Gallery(resultado)

    # ------------------------------------------------------------- Fase 3
    def _prompt(self, i):
        """Prompt de la imagen con índice i (de image_data; si no hay, del PNG)."""
        if i in self.cache_prompts:
            return self.cache_prompts[i]
        prompt = "None"
        if self.image_data is not None:
            uuid = self.indice_a_uuid_datos[i] or self.indice_a_uuid[i]
            if uuid in self.image_data.data:
                if not self.image_data.is_loaded(uuid):
                    self.image_data.load_metadata(uuid)
                prompt = self.image_data.get_prompt(uuid)
                if prompt is None:
                    prompt = "None"
        else:
            try:
                import cfg
                ruta = os.path.join(cfg.get_root(), self.nombres[i] + '.png')
                metadatos = cfg.read_png_metadata(ruta)
                if metadatos and metadatos.get('Prompt'):
                    prompt = metadatos['Prompt']
            except Exception:
                pass
        self.cache_prompts[i] = prompt
        return prompt

    def _mas_parecidos(self, vector, n, indices):
        """Los n índices (de la lista 'indices') más parecidos a 'vector'."""
        puntuados = [(producto_escalar(vector, self.vectores[i]), i) for i in indices]
        return [i for _, i in heapq.nlargest(n, puntuados)]

    def find_transition_prompts(self, uuid_1: str, uuid_2: str) -> list:
        """Llista de prompts que connecta uuid_1 amb uuid_2 (extrems inclosos)."""
        origen = self._buscar_indice(uuid_1)
        destino = self._buscar_indice(uuid_2)
        if origen is None or destino is None:
            return []
        if origen == destino:
            return [self._prompt(origen)]

        # Solo usamos como pasos intermedios imágenes con prompt real
        if self.con_prompt is None:
            self.con_prompt = [i for i in range(len(self.nombres)) if self._prompt(i) != "None"]

        v_origen = self.vectores[origen]
        v_destino = self.vectores[destino]
        punto_medio = [a + b for a, b in zip(v_origen, v_destino)]
        norma = math.sqrt(producto_escalar(punto_medio, punto_medio)) or 1.0
        punto_medio = [x / norma for x in punto_medio]

        # 1) Candidatos: vecinos del origen, del destino y del punto medio
        candidatos = set()
        candidatos.update(self._mas_parecidos(v_origen, self.VECINOS_EXTREMO, self.con_prompt))
        candidatos.update(self._mas_parecidos(v_destino, self.VECINOS_EXTREMO, self.con_prompt))
        candidatos.update(self._mas_parecidos(punto_medio, self.VECINOS_EXTREMO, self.con_prompt))
        candidatos.add(origen)
        candidatos.add(destino)
        nodos = list(candidatos)
        num_nodos = len(nodos)

        # 2) Matriz de similitudes entre candidatos
        sim = [[0.0] * num_nodos for _ in range(num_nodos)]
        for x in range(num_nodos):
            for y in range(x + 1, num_nodos):
                s = producto_escalar(self.vectores[nodos[x]], self.vectores[nodos[y]])
                sim[x][y] = s
                sim[y][x] = s

        # Grafo no dirigido: cada nodo se une a sus VECINOS_GRAFO más parecidos
        adyacencia = [dict() for _ in range(num_nodos)]
        for x in range(num_nodos):
            vecinos = heapq.nlargest(self.VECINOS_GRAFO,
                                     [(sim[x][y], y) for y in range(num_nodos) if y != x])
            for s, y in vecinos:
                peso = 1.0 - s
                adyacencia[x][y] = peso
                adyacencia[y][x] = peso

        # 3) Dijkstra
        inicio = nodos.index(origen)
        fin = nodos.index(destino)
        distancia = {inicio: 0.0}
        anterior = {}
        cola = [(0.0, inicio)]
        cerrados = set()
        while cola:
            d, x = heapq.heappop(cola)
            if x in cerrados:
                continue
            cerrados.add(x)
            if x == fin:
                break
            for y, peso in adyacencia[x].items():
                nueva = d + peso
                if nueva < distancia.get(y, float('inf')):
                    distancia[y] = nueva
                    anterior[y] = x
                    heapq.heappush(cola, (nueva, y))

        if fin not in cerrados:                      # sin camino: solo los extremos
            return [self._prompt(origen), self._prompt(destino)]

        camino = [fin]
        while camino[-1] != inicio:
            camino.append(anterior[camino[-1]])
        camino.reverse()
        return [self._prompt(nodos[x]) for x in camino]
