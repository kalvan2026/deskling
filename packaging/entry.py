"""打包入口。PyInstaller 从这里开始分析依赖。

真正的入口是 deskling.app:main，这里只负责把返回值变成退出码。
"""

import sys

from deskling.app import main

sys.exit(main())
