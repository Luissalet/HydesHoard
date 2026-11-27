"""Original synthetic samples for a runnable blind-review demonstration."""

from .models import Language, StylePair, TrialInput

_SAMPLES = {
    "es": (
        ("canal", "casual", "mirar el canal cuando amanece", "comprobar la corriente antes de salir"),
        ("invernadero", "technical", "medir la humedad del invernadero", "ajustar el riego por secciones"),
        ("puerto", "casual", "preparar un paseo por el puerto", "llevar un mapa que admita tachones"),
        ("taller", "technical", "ordenar las piezas del taller", "anotar el origen de cada mecanismo"),
        ("estación", "formal", "describir el acceso a la estación", "comprobar la señal antes del anuncio"),
    ),
    "en": (
        ("canal", "casual", "check the canal at dawn", "read the current before setting out"),
        ("greenhouse", "technical", "measure humidity in the greenhouse", "adjust each irrigation zone"),
        ("harbor", "casual", "plan a walk around the harbor", "bring a map that can take corrections"),
        ("workshop", "technical", "sort the workshop parts", "label the origin of every mechanism"),
        ("station", "formal", "describe the station entrance", "verify the signal before making the announcement"),
    ),
}
_REFERENCE = {
    "es": "Por partes. Primero toca {a}. Después conviene {b}. Si algo no cuadra, se apunta y se vuelve un paso atrás. "
          "Es trabajo pequeño, pero evita perseguir el mismo fallo toda la tarde. El cuaderno, como siempre, tiene más "
          "criterio cerrado que abierto bajo la lluvia.",
    "en": "One step at a time. First, {a}. Then {b}. If something looks wrong, write it down and go back one step. "
          "It takes a minute now and saves an afternoon of chasing the same fault. A notebook has better judgment "
          "when it is closed than when it is open in the rain.",
}
_REPLICA = {
    "es": "Empezaría por {a} y reservaría tiempo para {b}. Conviene anotar cada intento porque un detalle pequeño "
          "puede cambiar el resultado completo. Si la primera pasada falla, volvería al procedimiento anterior y "
          "revisaría cada condición, incluida la que parecía demasiado evidente para escribirla antes.",
    "en": "I would start by taking time to {a} and then {b}. Record the results of each attempt because a small "
          "detail can change the outcome. If the first pass fails, return to the previous procedure and check "
          "every condition, including the one that seemed too obvious to write down.",
}


def style_demo(lang: Language = "es") -> TrialInput:
    return TrialInput(synthetic=True, pairs=[
        StylePair(prompt_id=key, context=context, owner_authored=True, independently_completed=True,
                  owner_reply=_REFERENCE[lang].format(a=a, b=b), replica_reply=_REPLICA[lang].format(a=a, b=b))
        for key, context, a, b in _SAMPLES[lang]
    ])
