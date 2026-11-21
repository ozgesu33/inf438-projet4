import shutil

from src import config
from src.pipeline import executer_jour


def run_all(verbose: bool = True) -> list[dict]:
    if config.LAC.exists():
        shutil.rmtree(config.LAC)
    resultats = []
    for jour in config.JOURS:
        r = executer_jour(jour)
        resultats.append(r)
        if verbose:
            print(f"{r['jour']}  {r['statut']:<15} lues={r['lues']:<5} "
                  f"acceptées={r['acceptees']:<5} rejetées={r['rejetees']}")
    return resultats


if __name__ == "__main__":
    run_all()
