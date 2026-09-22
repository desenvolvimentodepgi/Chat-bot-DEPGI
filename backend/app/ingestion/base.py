"""Abstração base para fontes documentais e modelos de dados de inventário."""

from abc import ABC, abstractmethod
from typing import List, Optional
from pydantic import BaseModel, Field


# Tipos MIME suportados para a base de conhecimento institucional EMSERH
SUPPORTED_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # .docx
    "application/msword",  # .doc
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",  # .xlsx
    "application/vnd.ms-excel",  # .xls
    "application/vnd.ms-excel.sheet.macroenabled.12",  # .xlsm (leitura de metadados sem execução de macros)
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",  # .pptx
    "application/vnd.ms-powerpoint",  # .ppt
    "text/plain",
    "text/csv",
    "application/vnd.google-apps.document",
    "application/vnd.google-apps.spreadsheet",
    "application/vnd.google-apps.presentation",
}

FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"
SHORTCUT_MIME_TYPE = "application/vnd.google-apps.shortcut"


class FileInventoryItem(BaseModel):
    """Representa os metadados coletados de um arquivo no inventário."""

    file_id: str
    name: str
    mime_type: str
    modified_time: Optional[str] = None
    size: Optional[int] = None
    parent_id: Optional[str] = None
    folder_path: str = "/"
    web_view_link: Optional[str] = None
    status: str = "supported"  # supported, ignored, permission_denied, error


class FolderInventoryItem(BaseModel):
    """Representa uma pasta localizada durante a varredura hierárquica."""

    folder_id: str
    name: str
    parent_id: Optional[str] = None
    folder_path: str = "/"


class InventoryReport(BaseModel):
    """Estrutura consolidada do relatório de inventário."""

    timestamp: str
    execution_time_seconds: float
    root_folder_id: str
    total_folders: int = 0
    total_files: int = 0
    supported_files: int = 0
    ignored_files: int = 0
    permission_denied_files: int = 0
    error_files: int = 0
    errors: List[str] = Field(default_factory=list)
    folders: List[FolderInventoryItem] = Field(default_factory=list)
    files: List[FileInventoryItem] = Field(default_factory=list)


class DiscoveredFolderItem(BaseModel):
    """Representa os metadados de uma pasta descoberta compartilhada com a conta de serviço."""

    name: str
    file_id: str
    mime_type: str
    modified_time: Optional[str] = None
    web_view_link: Optional[str] = None
    parent_id: Optional[str] = None


class DocumentSource(ABC):
    """Interface abstrata para integração com repositórios de documentos."""

    @abstractmethod
    def scan_inventory(
        self,
        root_folder_id: str,
        max_files: Optional[int] = None,
    ) -> InventoryReport:
        """Executa a varredura recursiva de inventário em modo somente leitura."""
        pass

    @abstractmethod
    def discover_shared_folders(self) -> List[DiscoveredFolderItem]:
        """Descobre pastas compartilhadas diretamente com as credenciais em modo somente leitura."""
        pass

