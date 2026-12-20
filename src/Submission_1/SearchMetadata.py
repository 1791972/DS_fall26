# -*- coding: utf-8 -*-
"""
SearchMetadata.py : ** REQUIRED ** El vostre codi de la classe SearchMetadata.

Aquesta classe s'encarrega de cercar imatges segons criteris basats en metadades.

Funcionalitat:
    - Cercar imatges que continguin una subcadena en les seves metadades
    - Combinar resultats de cerques amb operadors lògics (AND, OR)

Mètodes a implementar:
    - prompt(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp Prompt.

    - model(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp Model.

    - seed(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp Seed.

    - cfg_scale(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp CFG_Scale.

    - steps(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp Steps.

    - sampler(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp Sampler.

    - date(sub: str) -> list
        Retorna una llista d'UUID de les imatges que contenen 'sub'
        en el camp Created_Date.

    - and_operator(list1: list, list2: list) -> list
        Retorna una llista amb els UUID que apareixen en AMBDUES llistes.
        (Intersecció de conjunts)

    - or_operator(list1: list, list2: list) -> list
        Retorna una llista amb els UUID que apareixen en QUALSEVOL de
        les dues llistes, sense duplicats.
        (Unió de conjunts)

Notes:
    - Les cerques són case-sensitive (distingeixen majúscules/minúscules)
    - Utilitzeu str.find() per cercar subcadenes
    - Les llistes retornades poden estar buides
    - Els operadors lògics NO modifiquen les llistes originals
    - Aquests mètodes NO retornen objectes Gallery, sinó llistes simples
"""


class SearchMetadata:
    """Optimització 2n lliurament:
    Per a cada camp es construeix UNA vegada un índex  valor_distint -> [uuids].
    Moltes imatges comparteixen valor ("None", models, dates, prompts repetits...),
    així que la subcadena només es busca als valors distints, no a les 10.000
    imatges. A més, el resultat de cada cerca es guarda en una memòria cau.
    Si ImageData canvia (afegir/esborrar/recarregar), l'índex es reconstrueix."""

    def __init__(self, image_data):
        self.image_data = image_data
        self.indices = {}           # nombre del campo -> (valores distintos, listas de uuids)
        self.cache = {}             # (nombre del campo, sub) -> tupla de uuids
        self.version_vista = None

    def __str__(self):
        return "SearchMetadata(" + str(len(self.image_data)) + " imatges)"

    def _version_actual(self):
        return (getattr(self.image_data, "version", None), len(self.image_data))

    def _construir_indice(self, obtener):
        """Agrupa las imágenes por el valor del campo: valor -> [uuids]."""

        grupos = {}
        for uuid in self.image_data.get_uuids():
            if not self.image_data.is_loaded(uuid):
                self.image_data.load_metadata(uuid)
            valor = obtener(uuid)
            if valor is None:
                continue
            valor = str(valor)
            if valor in grupos:
                grupos[valor].append(uuid)
            else:
                grupos[valor] = [uuid]
        return (list(grupos.keys()), list(grupos.values()))

    def _buscar(self, obtener, sub: str) -> list:
        """Retorna els UUID per als quals obtener(uuid) conté la subcadena 'sub'."""

        if sub is None:
            return []
        sub = str(sub)

        # Si ImageData ha cambiado, tiramos índices y caché
        if self._version_actual() != self.version_vista:
            self.indices = {}
            self.cache = {}

        campo = obtener.__name__            # 'get_prompt', 'get_model', ...
        clave = (campo, sub)
        if clave in self.cache:
            return list(self.cache[clave])

        if campo not in self.indices:
            self.indices[campo] = self._construir_indice(obtener)
            self.version_vista = self._version_actual()   # load_metadata puede haberla cambiado
        valores, grupos = self.indices[campo]

        resultado = []
        for i in range(len(valores)):
            if valores[i].find(sub) != -1:
                resultado.extend(grupos[i])

        self.cache[clave] = tuple(resultado)
        return resultado

    def prompt(self, sub: str) -> list:
        return self._buscar(self.image_data.get_prompt, sub)

    def model(self, sub: str) -> list:
        return self._buscar(self.image_data.get_model, sub)

    def seed(self, sub: str) -> list:
        return self._buscar(self.image_data.get_seed, sub)

    def cfg_scale(self, sub: str) -> list:
        return self._buscar(self.image_data.get_cfg_scale, sub)

    def steps(self, sub: str) -> list:
        return self._buscar(self.image_data.get_steps, sub)

    def sampler(self, sub: str) -> list:
        return self._buscar(self.image_data.get_sampler, sub)

    def date(self, sub: str) -> list:
        return self._buscar(self.image_data.get_created_date, sub)

    def generated(self, sub: str) -> list:
        return self._buscar(self.image_data.get_generated, sub)

    def dimensions(self, width, height) -> list:
        """UUID de les imatges amb exactament aquestes dimensions (width, height)."""

        resultado = []
        try:
            width = int(width)
            height = int(height)
        except (TypeError, ValueError):
            return resultado

        for uuid in self.image_data.get_uuids():
            if not self.image_data.is_loaded(uuid):
                self.image_data.load_metadata(uuid)
            if self.image_data.get_dimensions(uuid) == (width, height):
                resultado.append(uuid)
        return resultado

    def and_operator(self, list1: list, list2: list) -> list:
        """UUID que apareixen en AMBDUES llistes (sense modificar-les)."""

        list1 = list1 if list1 is not None else []
        list2 = list2 if list2 is not None else []
        en_segunda = set(list2)
        vistos = set()
        resultado = []
        for uuid in list1:
            if uuid in en_segunda and uuid not in vistos:
                vistos.add(uuid)
                resultado.append(uuid)
        return resultado

    def or_operator(self, list1: list, list2: list) -> list:
        """UUID que apareixen en QUALSEVOL de les dues llistes, sense duplicats."""

        list1 = list1 if list1 is not None else []
        list2 = list2 if list2 is not None else []
        vistos = set()
        resultado = []
        for uuid in list1:
            if uuid not in vistos:
                vistos.add(uuid)
                resultado.append(uuid)
        for uuid in list2:
            if uuid not in vistos:
                vistos.add(uuid)
                resultado.append(uuid)
        return resultado
