import sys
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QPushButton, QListWidget, QLabel, QFrame
)
from PyQt5.QtWebEngineWidgets import QWebEngineView
from PyQt5.QtWebChannel import QWebChannel
from PyQt5.QtCore import QObject, pyqtSlot, pyqtSignal, QUrl

# This Bridge class will receive signals from the JavaScript in the web view
class Bridge(QObject):
    # Signal to send the clicked coordinates to the main window
    mapClicked = pyqtSignal(float, float)

    @pyqtSlot(float, float)
    def onMapClicked(self, lat, lng):
        """
        This method is called from JavaScript when the map is clicked.
        It emits a signal to be handled by the Python application.
        """
        self.mapClicked.emit(lat, lng)

class MapWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.markers = []  # To store the (lat, lng) tuples
        self.initUI()

    def initUI(self):
        self.setWindowTitle("Map Marker Placer (4 Markers) - PyQt5")
        self.setGeometry(100, 100, 1000, 800)

        # Main layout
        layout = QVBoxLayout()
        self.setLayout(layout)

        # --- Top Control Panel ---
        control_frame = QFrame()
        control_frame.setFrameShape(QFrame.StyledPanel)  # PyQt5 Style
        control_layout = QVBoxLayout(control_frame)
        
        # Instruction Label
        self.info_label = QLabel("Click on the map to add up to 4 markers.")
        control_layout.addWidget(self.info_label)

        # List to display coordinates
        self.coord_list_widget = QListWidget()
        self.coord_list_widget.setMaximumHeight(120)  # Limit height
        control_layout.addWidget(self.coord_list_widget)

        # Clear Button
        self.clear_button = QPushButton("Clear All Markers")
        self.clear_button.clicked.connect(self.clear_markers)
        control_layout.addWidget(self.clear_button)

        layout.addWidget(control_frame)

        # --- Web View for the Map ---
        self.web_view = QWebEngineView()
        layout.addWidget(self.web_view, 1)  # Give web view extra stretch factor

        # --- Setup Python-to-JavaScript Bridge ---
        
        # 1. Create the Bridge object
        self.bridge = Bridge()
        
        # 2. Create a QWebChannel
        self.channel = QWebChannel()
        
        # 3. Register the bridge object with the channel, naming it "bridge"
        self.channel.registerObject("bridge", self.bridge)
        
        # 4. Set the channel on the web view's page
        self.web_view.page().setWebChannel(self.channel)

        # Connect the bridge's signal to our Python handler
        self.bridge.mapClicked.connect(self.handle_map_click)

        # 5. Load the HTML content
        self.web_view.setHtml(self.get_map_html(), QUrl("qrc:///"))

    def get_map_html(self):
        """
        Returns the HTML/JS code for the Leaflet map.
        *** Now includes satellite tile layer ***
        """
        return """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Map</title>
            <meta charset="utf-8" />
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            
            <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
            <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
            
            <script src="qrc:///qtwebchannel/qwebchannel.js"></script>
            
            <style>
                body { margin: 0; padding: 0; }
                #map { height: 100vh; width: 100%; }
            </style>
        </head>
        <body>
            <div id="map"></div>
            <script>
                // 1. Initialize the map
                var map = L.map('map').setView([19.4326, -99.1332], 12); // Centered on Mexico City
                
                // *** NEW: SATELLITE VIEW ***
                // Using Esri's free satellite layer
                L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
                    attribution: 'Tiles &copy; Esri &mdash; Source: Esri, i-cubed, USDA, USGS, AEX, GeoEye, Getmapping, Aerogrid, IGN, IGP, UPR-EGP, and the GIS User Community'
                }).addTo(map);

                // --- Old OpenStreetMap Layer ---
                // L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                //     attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                // }).addTo(map);

                var markerLayer = L.layerGroup().addTo(map); // Layer to hold our markers
                var pythonBridge; // This will hold the reference to our Python Bridge object

                // 2. Setup the WebChannel
                new QWebChannel(qt.webChannelTransport, function(channel) {
                    // Get the 'bridge' object we registered in Python
                    pythonBridge = channel.objects.bridge;
                });

                // 3. Handle map click event
                map.on('click', function(e) {
                    if (pythonBridge) {
                        // Send the coordinates to our Python Bridge
                        pythonBridge.onMapClicked(e.latlng.lat, e.latlng.lng);
                    }
                });

                // --- Functions to be called FROM Python ---
                
                function addMarker(lat, lng) {
                    L.marker([lat, lng]).addTo(markerLayer);
                }
                
                function clearMarkers() {
                    markerLayer.clearLayers();
                }
            </script>
        </body>
        </html>
        """

    @pyqtSlot(float, float)
    def handle_map_click(self, lat, lng):
        """
        Handles the map click signal from the Bridge.
        """
        if len(self.markers) < 4:
            # Add marker to our Python list
            self.markers.append((lat, lng))
            
            # Add to the UI list
            item_text = f"Marker {len(self.markers)}: ({lat:.5f}, {lng:.5f})"
            self.coord_list_widget.addItem(item_text)
            
            # Tell JavaScript to physically draw the marker on the map
            self.web_view.page().runJavaScript(f"addMarker({lat}, {lng});")
            
            if len(self.markers) == 4:
                self.info_label.setText("All 4 markers placed! Coordinates are final.")
                # You now have all 4 coordinates
                print("--- Final 4 Marker Coordinates ---")
                print(self.markers)
                print("-----------------------------------")
        else:
            self.info_label.setText("Maximum of 4 markers reached. Please 'Clear' to start over.")
            
    def clear_markers(self):
        """
        Clears the markers from the Python list, the UI list, and the map.
        """
        # 1. Clear Python list
        self.markers = []
        
        # 2. Clear UI list
        self.coord_list_widget.clear()
        
        # 3. Tell JavaScript to clear markers from the map
        self.web_view.page().runJavaScript("clearMarkers();")
        
        # 4. Reset label
        self.info_label.setText("Click on the map to add up to 4 markers.")

if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MapWindow()
    window.show()
    sys.exit(app.exec_())  # Use exec_() for PyQt5