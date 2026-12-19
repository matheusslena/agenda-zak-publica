from django import forms

from django.utils import timezone

from .models import Playbook, validar_rrule


class TarefaForm(forms.Form):
    titulo = forms.CharField(label="Título", max_length=160)
    playbook = forms.ModelChoiceField(label="Procedimento", queryset=Playbook.objects.none(), required=False,
                                      empty_label="Sem procedimento")
    data = forms.DateField(label="Data", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    data_fim = forms.DateField(label="Até", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hora = forms.TimeField(label="Horário", required=False, widget=forms.TimeInput(attrs={"type": "time"}))
    local = forms.CharField(label="Local", max_length=200, required=False)
    descricao = forms.CharField(label="Descrição", max_length=4000, required=False,
                                widget=forms.Textarea(attrs={"rows": 4}))
    repetir = forms.ChoiceField(label="Repetir", required=False,
                                choices=[("", "Não repete"), ("diaria", "Todos os dias"),
                                         ("uteis", "Dias úteis (seg a sex)"), ("semanal", "Toda semana")])
    repetir_ate = forms.DateField(label="Repetir até", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        dados = super().clean()
        if dados.get("repetir") and dados.get("data_fim"):
            raise forms.ValidationError("Use “Até” (tarefa de vários dias) ou “Repetir”, não os dois.")
        return dados

    def __init__(self, *args, agenda, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["playbook"].queryset = Playbook.objects.filter(agenda=agenda)


class DetalhesForm(forms.Form):
    titulo = forms.CharField(label="Título", max_length=200, required=False)
    data = forms.DateField(label="Data", widget=forms.DateInput(attrs={"type": "date"}))
    data_fim = forms.DateField(label="Até", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hora = forms.TimeField(label="Horário", required=False, widget=forms.TimeInput(attrs={"type": "time"}))
    local = forms.CharField(label="Local", max_length=200, required=False)
    descricao = forms.CharField(label="Descrição", max_length=4000, required=False)


class PendenciaForm(forms.Form):
    descricao = forms.CharField(label="O que falta", max_length=240)
    responsavel = forms.CharField(label="Responsável", max_length=80, required=False)
    prazo = forms.DateField(label="Prazo", required=False)


def primeiro_erro(form):
    for campo, erros in form.errors.items():
        if campo not in form.fields:  # erro geral (clean), sem campo
            return str(erros[0])
        rotulo = form.fields[campo].label or campo
        return f"{rotulo}: {erros[0]}"
    return "Dados inválidos."


class ProcedimentoForm(forms.Form):
    titulo = forms.CharField(label="Título", max_length=120)
    resumo = forms.CharField(label="Resumo", max_length=240, required=False)
    passos = forms.CharField(label="Passos (um por linha)", widget=forms.Textarea(attrs={"rows": 8}))
    dicas = forms.CharField(label="Dicas (uma por linha)", required=False, widget=forms.Textarea(attrs={"rows": 4}))

    def clean_passos(self):
        passos = self.cleaned_data["passos"]
        if not [linha for linha in passos.splitlines() if linha.strip()]:
            raise forms.ValidationError("Escreva ao menos um passo.")
        return passos


class RotinaForm(forms.Form):
    titulo = forms.CharField(label="Título", max_length=160)
    playbook = forms.ModelChoiceField(label="Procedimento", queryset=Playbook.objects.none(), required=False,
                                      empty_label="Sem procedimento")
    rrule = forms.CharField(label="Recorrência (RFC 5545)", max_length=200, validators=[validar_rrule],
                            help_text="Ex.: FREQ=DAILY · FREQ=WEEKLY;BYDAY=FR · FREQ=MONTHLY;BYMONTHDAY=1")
    inicio = forms.DateField(label="Começa em", initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}))
    fim = forms.DateField(label="Repetir até (opcional)", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hora = forms.TimeField(label="Horário", required=False, widget=forms.TimeInput(attrs={"type": "time"}))
    local = forms.CharField(label="Local", max_length=200, required=False)
    descricao = forms.CharField(label="Descrição", max_length=4000, required=False, widget=forms.Textarea(attrs={"rows": 3}))
    ativa = forms.BooleanField(label="Ativa", required=False, initial=True)

    def clean(self):
        dados = super().clean()
        if dados.get("fim") and dados.get("inicio") and dados["fim"] < dados["inicio"]:
            raise forms.ValidationError("A rotina não pode terminar antes de começar.")
        return dados

    def __init__(self, *args, agenda, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["playbook"].queryset = Playbook.objects.filter(agenda=agenda)
