from django.db import migrations
from django.db.models import OuterRef, Subquery


def copiar_agenda(apps, schema_editor):
    """Pendências e histórico guardam a agenda da tarefa (a chave de cada linha é a da agenda)."""
    Tarefa = apps.get_model("painel", "Tarefa")
    for nome in ("Pendencia", "HistoricoStatus"):
        apps.get_model("painel", nome).objects.filter(agenda__isnull=True).update(
            agenda_id=Subquery(Tarefa.objects.filter(pk=OuterRef("tarefa_id")).values("agenda_id")[:1])
        )


class Migration(migrations.Migration):
    dependencies = [("painel", "0008_campos_cifraveis")]
    operations = [migrations.RunPython(copiar_agenda, migrations.RunPython.noop)]
