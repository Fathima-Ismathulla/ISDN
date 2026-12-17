from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField, SelectField, DateField
from wtforms.validators import DataRequired, Length, EqualTo
from project.models import db, Role
import inspect

class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    submit = SubmitField('Login')

class SignupForm(FlaskForm):
    full_name = StringField('Full Name', validators=[DataRequired()])
    dob = DateField('Date of Birth', validators=[DataRequired()])
    contact = StringField('Contact', validators=[DataRequired()])
    username = StringField('Username', validators=[DataRequired(), Length(min=4, max=25)])
    role_id = SelectField('Role', coerce=int, choices=[])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=6)])
    confirm_password = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Sign Up')
    
    def __init__(self, *args, **kwargs):
        super(SignupForm, self).__init__(*args, **kwargs)
        # Dynamically get the primary key column name from the Role model
        self.role_id.choices = self._get_role_choices()
    
    def _get_role_choices(self):
        # Get the primary key column name dynamically
        pk_column = Role.__table__.primary_key.columns.values()[0]
        pk_name = pk_column.name
        
        # Query roles and use the actual column names
        roles = Role.query.all()
        choices = []
        for r in roles:
            role_id = getattr(r, pk_name)
            role_name = r.role_name
            choices.append((role_id, role_name))
        return choices
