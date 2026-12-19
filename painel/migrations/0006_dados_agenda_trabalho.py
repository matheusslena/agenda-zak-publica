from django.db import migrations


def tudo_para_trabalho(apps, schema_editor):
    """Tudo o que já existia vira a agenda Trabalho do respectivo dono (a senha é definida no primeiro acesso)."""
    Agenda = apps.get_model("painel", "Agenda")
    for nome in ("Tarefa", "Playbook", "RegraRecorrente"):
        Modelo = apps.get_model("painel", nome)
        for dono_id in Modelo.objects.filter(agenda__isnull=True).values_list("dono_id", flat=True).distinct():
            agenda, _ = Agenda.objects.get_or_create(dono_id=dono_id, tipo="trabalho")
            Modelo.objects.filter(dono_id=dono_id, agenda__isnull=True).update(agenda=agenda)


class Migration(migrations.Migration):
    dependencies = [("painel", "0005_agendas")]
    operations = [migrations.RunPython(tudo_para_trabalho, migrations.RunPython.noop)]
