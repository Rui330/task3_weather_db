import flet as ft
import requests
import datetime
import sqlite3
import os

# --- 設定・定数 ---
DB_NAME = "weather.db"
AREA_URL = "http://www.jma.go.jp/bosai/common/const/area.json"
FORECAST_URL_TEMPLATE = "https://www.jma.go.jp/bosai/forecast/data/forecast/{}.json"
ICON_URL_TEMPLATE = "https://www.jma.go.jp/bosai/forecast/img/{}.svg"

def init_db():
    """データベースとテーブルの初期化"""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    # 天気予報テーブル：地域コードと日付の組み合わせを主キー（ユニーク）にする
    c.execute('''
        CREATE TABLE IF NOT EXISTS forecasts (
            area_code TEXT,
            date TEXT,
            weather TEXT,
            weather_code TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (area_code, date)
        )
    ''')
    conn.commit()
    conn.close()

def save_forecasts_to_db(area_code, forecast_list):
    """取得した予報データをDBに保存（UPSERT: あれば更新、なければ挿入）"""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    for f in forecast_list:
        c.execute('''
            INSERT OR REPLACE INTO forecasts (area_code, date, weather, weather_code)
            VALUES (?, ?, ?, ?)
        ''', (area_code, f['date'], f['weather'], f['code']))
    conn.commit()
    conn.close()

def get_forecasts_from_db(area_code):
    """DBから指定した地域の予報データを取得"""
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    # 日付順に取得
    c.execute('''
        SELECT date, weather, weather_code 
        FROM forecasts 
        WHERE area_code = ? 
        ORDER BY date ASC
    ''', (area_code,))
    rows = c.fetchall()
    conn.close()
    
    # 辞書リスト形式に変換して返す
    result = []
    for row in rows:
        result.append({
            "date": row[0],
            "weather": row[1],
            "code": row[2]
        })
    return result

def main(page: ft.Page):
    page.title = "天気予報アプリ (DB版)"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.window_width = 1000
    page.window_height = 700

    # アプリ起動時にDB初期化
    init_db()

    # --- データ取得・整形用関数 ---
    
    def get_area_data():
        """地域リストを取得（ここはAPIから直接取得でOK、またはOptionでDB化も可）"""
        try:
            response = requests.get(AREA_URL)
            data = response.json()
            regions = {}
            centers = data['centers']
            offices = data['offices']
            for c_code, c_info in centers.items():
                region_name = c_info['name']
                regions[region_name] = []
                for child_code in c_info['children']:
                    if child_code in offices:
                        regions[region_name].append({
                            "code": child_code,
                            "name": offices[child_code]['name']
                        })
            return regions
        except Exception as e:
            print(f"Error fetching area data: {e}")
            return {}

    def fetch_api_and_save(area_code):
        """APIからデータを取得し、整形してDBに保存する"""
        try:
            url = FORECAST_URL_TEMPLATE.format(area_code)
            response = requests.get(url)
            data = response.json()
            
            report = data[0]
            time_series = report['timeSeries']
            weather_series = time_series[0]
            dates = weather_series['timeDefines']
            weathers = weather_series['areas'][0]['weathers']
            weather_codes = weather_series['areas'][0]['weatherCodes']
            
            forecast_list = []
            for i in range(len(dates)):
                date_str = dates[i].replace("Z", "+00:00")
                try:
                    date_obj = datetime.datetime.fromisoformat(date_str)
                except ValueError:
                    date_str = date_str.replace("+00:00", "")
                    date_obj = datetime.datetime.strptime(date_str, "%Y-%m-%dT%H:%M:%S")

                formatted_date = date_obj.strftime("%Y-%m-%d")
                
                forecast_list.append({
                    "date": formatted_date,
                    "weather": weathers[i],
                    "code": weather_codes[i],
                })
            
            # ここでDBに保存！
            save_forecasts_to_db(area_code, forecast_list)
            return True

        except Exception as e:
            print(f"Error fetching/saving forecast: {e}")
            return False

    # --- UI構築 ---

    forecast_grid = ft.Row(wrap=True, spacing=20, alignment=ft.MainAxisAlignment.START)
    status_text = ft.Text("", color="blue") # DB経由かどうかを表示する用
    
    content_area = ft.Column(
        [
            ft.Text("地域を選択してください", size=20, weight=ft.FontWeight.BOLD),
            status_text,
            forecast_grid
        ],
        expand=True,
        scroll=ft.ScrollMode.AUTO
    )

    def display_forecast(e):
        """地域選択時の処理：API取得 -> DB保存 -> DB読込 -> 表示"""
        area_code = e.control.data
        area_name = e.control.title.value
        
        # UIリセット
        content_area.controls[0].value = f"{area_name}の天気予報"
        forecast_grid.controls.clear()
        status_text.value = "データ取得中..."
        page.update()
        
        # 1. APIから最新を取得してDBに保存
        # （実運用では「DBに今日のデータがなければAPIを叩く」等の判定を入れますが、
        #   課題要件「API->DB移行」を明確にするため、毎回APIから取得してDBを更新し、DBから表示します）
        success = fetch_api_and_save(area_code)
        
        if success:
            # 2. DBからデータを読み込む
            forecasts = get_forecasts_from_db(area_code)
            status_text.value = "※ データベースから表示しています"
        else:
            forecasts = []
            status_text.value = "データの取得に失敗しました"

        # 3. 表示
        for f in forecasts:
            icon_url = ICON_URL_TEMPLATE.format(f['code'])
            card = ft.Container(
                content=ft.Column([
                    ft.Text(f['date'], weight=ft.FontWeight.BOLD),
                    ft.Image(src=icon_url, width=80, height=80),
                    ft.Text(f['weather'], size=12, text_align=ft.TextAlign.CENTER),
                ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                width=150,
                height=200,
                bgcolor="white",
                border_radius=10,
                padding=10,
                shadow=ft.BoxShadow(blur_radius=5, color="grey")
            )
            forecast_grid.controls.append(card)
        
        page.update()

    # サイドバー構築
    area_data = get_area_data()
    sidebar_controls = []

    for region_name, prefs in area_data.items():
        pref_tiles = []
        for pref in prefs:
            tile = ft.ListTile(
                title=ft.Text(pref['name']),
                data=pref['code'], 
                on_click=display_forecast
            )
            pref_tiles.append(tile)
        
        expansion = ft.ExpansionTile(
            title=ft.Text(region_name),
            controls=pref_tiles
        )
        sidebar_controls.append(expansion)

    sidebar = ft.Container(
        content=ft.ListView(controls=sidebar_controls, expand=True),
        width=250,
        padding=10,
        bgcolor="#ECEFF1",
        border=ft.border.only(right=ft.BorderSide(1, "grey"))
    )

    page.add(
        ft.Row(
            [
                sidebar,
                ft.VerticalDivider(width=1),
                ft.Container(content=content_area, expand=True, padding=20)
            ],
            expand=True
        )
    )

ft.app(target=main)