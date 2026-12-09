from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('club', '0026_career_fields')]
    operations = [
        migrations.RemoveField(
            model_name='profile',
            name='opportunity',
        ),
        migrations.AddConstraint(
            model_name='workexperience',
            constraint=models.CheckConstraint(condition=models.Q(('is_current', False), ('end__isnull', True), _connector='OR'), name='current_job_has_no_end'),
        ),
        migrations.AddConstraint(
            model_name='workexperience',
            constraint=models.CheckConstraint(condition=models.Q(('can_refer', False), ('is_current', True), _connector='OR'), name='referral_at_current_job'),
        ),
        migrations.AddConstraint(
            model_name='workexperience',
            constraint=models.CheckConstraint(condition=models.Q(('is_primary', False), models.Q(('is_current', True), ('is_visible', True)), _connector='OR'), name='primary_job_is_public_current'),
        ),
        migrations.AddConstraint(
            model_name='workexperience',
            constraint=models.UniqueConstraint(condition=models.Q(('is_primary', True)), fields=('profile',), name='one_primary_job_per_profile'),
        ),
    ]
