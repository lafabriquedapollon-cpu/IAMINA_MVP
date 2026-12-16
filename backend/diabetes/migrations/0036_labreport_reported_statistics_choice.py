"""Document classification only; reuse the existing LabReport storage."""
from django.db import migrations, models

class Migration(migrations.Migration):
    dependencies=[("diabetes","0035_diabetesprofile_optional_type_codes")]
    operations=[
        migrations.AlterField(model_name="labreport",name="document_type",
            field=models.CharField(max_length=32,default="unknown",choices=[
                ("lab_report","Bilan biologique"),("cgm_export","Export CGM"),
                ("reported_glucose_statistics","Statistiques glycémiques rapportées"),
                ("glucose_log","Carnet glycémique"),("prescription","Ordonnance"),
                ("medical_report","Compte-rendu médical"),("unknown","Inconnu"),
            ])),
    ]
