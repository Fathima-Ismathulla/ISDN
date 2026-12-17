from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, SubmitField, SelectField, DateField, BooleanField
from wtforms.validators import DataRequired, Length, EqualTo, Optional
from project.models import db, Role, User


class UserForm(FlaskForm):
    """Form for creating and editing users"""
    emp_id = StringField('Employee ID', validators=[DataRequired(), Length(max=50)])
    full_name = StringField('Full Name', validators=[DataRequired(), Length(max=255)])
    dob = DateField('Date of Birth', validators=[DataRequired()])
    contact = StringField('Contact', validators=[DataRequired(), Length(max=45)])
    username = StringField('Username', validators=[DataRequired(), Length(min=4, max=100)])
    email = StringField('Email', validators=[Optional(), Length(max=200)])
    gender = SelectField('Gender', choices=[('', 'Select Gender'), ('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')], validators=[Optional()])
    role_id = SelectField('Role', coerce=int, choices=[], validators=[DataRequired()])
    emp_status = SelectField('Employment Status', choices=[('Active', 'Active'), ('Inactive', 'Inactive'), ('On Leave', 'On Leave'), ('Terminated', 'Terminated')], validators=[DataRequired()])
    password = PasswordField('Password', validators=[Optional(), Length(min=6)])
    confirm_password = PasswordField('Confirm Password', validators=[EqualTo('password')])
    submit = SubmitField('Save User')

    def __init__(self, *args, **kwargs):
        super(UserForm, self).__init__(*args, **kwargs)
        self.role_id.choices = self._get_role_choices()

    def _get_role_choices(self):
        roles = Role.query.all()
        choices = [(0, 'Select Role')]
        for r in roles:
            choices.append((r.role_id, r.role_name))
        return choices

    def validate_username(self, field):
        user = User.query.filter_by(username=field.data).first()
        # If editing (user_id exists in form), skip validation for current user
        if hasattr(self, 'user_id') and self.user_id:
            if user and user.id != self.user_id:
                raise ValidationError('Username already exists.')
        elif user:
            raise ValidationError('Username already exists.')


class UserEditForm(FlaskForm):
    """Form for editing existing users (without password)"""
    emp_id = StringField('Employee ID', validators=[DataRequired(), Length(max=50)])
    full_name = StringField('Full Name', validators=[DataRequired(), Length(max=255)])
    dob = DateField('Date of Birth', validators=[DataRequired()])
    contact = StringField('Contact', validators=[DataRequired(), Length(max=45)])
    username = StringField('Username', validators=[DataRequired(), Length(min=4, max=100)])
    email = StringField('Email', validators=[Optional(), Length(max=200)])
    gender = SelectField('Gender', choices=[('', 'Select Gender'), ('Male', 'Male'), ('Female', 'Female'), ('Other', 'Other')], validators=[Optional()])
    role_id = SelectField('Role', coerce=int, choices=[], validators=[DataRequired()])
    emp_status = SelectField('Employment Status', choices=[('Active', 'Active'), ('Inactive', 'Inactive'), ('On Leave', 'On Leave'), ('Terminated', 'Terminated')], validators=[DataRequired()])
    submit = SubmitField('Update User')

    def __init__(self, *args, **kwargs):
        super(UserEditForm, self).__init__(*args, **kwargs)
        self.role_id.choices = self._get_role_choices()

    def _get_role_choices(self):
        roles = Role.query.all()
        choices = [(0, 'Select Role')]
        for r in roles:
            choices.append((r.role_id, r.role_name))
        return choices


class ChangePasswordForm(FlaskForm):
    """Form for changing user password"""
    password = PasswordField('New Password', validators=[DataRequired(), Length(min=6)])
    confirm_password = PasswordField('Confirm Password', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Change Password')


class RoleForm(FlaskForm):
    """Form for creating and editing roles"""
    role_name = StringField('Role Name', validators=[DataRequired(), Length(max=50)])
    submit = SubmitField('Save Role')

    def validate_role_name(self, field):
        role = Role.query.filter_by(role_name=field.data).first()
        if role:
            if hasattr(self, 'role_id') and self.role_id:
                if role.role_id != self.role_id:
                    raise ValidationError('Role already exists.')
            else:
                raise ValidationError('Role already exists.')


class UserSearchForm(FlaskForm):
    """Form for searching users"""
    search = StringField('Search', validators=[Optional()])
    role_filter = SelectField('Filter by Role', coerce=int, choices=[], validators=[Optional()])
    status_filter = SelectField('Filter by Status', choices=[('', 'All Status'), ('Active', 'Active'), ('Inactive', 'Inactive'), ('On Leave', 'On Leave'), ('Terminated', 'Terminated')], validators=[Optional()])
    submit = SubmitField('Search')

    def __init__(self, *args, **kwargs):
        super(UserSearchForm, self).__init__(*args, **kwargs)
        roles = Role.query.all()
        choices = [(0, 'All Roles')]
        for r in roles:
            choices.append((r.role_id, r.role_name))
        self.role_filter.choices = choices
