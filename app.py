import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv('project/.env')

from project import create_app

app = create_app()

if __name__ == '__main__':
    port = int(os.getenv('PORT', 5009))
    debug = os.getenv('FLASK_ENV', 'development') == 'development'
    app.run(host='0.0.0.0', port=port, debug=debug)
