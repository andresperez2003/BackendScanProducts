def patron_contiene(texto: str) -> str:
    """Patrón de ILIKE (con escape "\\") que busca el texto en cualquier parte.

    % y _ escritos en el buscador se escapan para que se busquen tal cual.
    """
    escapado = texto.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escapado}%"
